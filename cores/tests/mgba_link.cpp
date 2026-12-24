/* Tests for the mGBA link cable patch (cores/patches/mgba.py), run against a
 * native build of the core:
 *
 *   make -f Makefile.libretro platform=unix        (in the patched mgba)
 *   g++ -O2 -Isrc/platform/libretro mgba_link.cpp -ldl -o mgba_link
 *
 *   mgba_link link <core.so> <game1> <game2> <script> <frames> <random from> [shot prefix] [save1] [save2]
 *       drives the core as sync.js does: a snapshot before every frame, loaded
 *       back (reload mode), and random rewinds with wrong buttons. A run with
 *       rewinds has to match a straight one, every frame. Pictures (side by
 *       side) are written as <prefix>-N.ppm at six points, or at the frames a
 *       script line "<frame> shot" names (play mode: "<frame> reset" presses Reset).
 *       SAMECORE=1 runs both in one loaded core, the second from the first one's
 *       opening state (Genesis Plus GX saves a function pointer in its states).
 *       STATEOUT=<file> STATEAT=<frame> writes that frame's reference state.
 *   mgba_link play <core.so> <game1> <game2> <state in|-> <script> <frames> <shot prefix> <state out>
 *       a few screens at a time, going on from a state; VIEW=0|1 shows one
 *       machine as a player's page does (default: both), LOAD2=1 loads twice.
 *   mgba_link solo <old.so> <new.so> <game> <frames>
 *       one GBA: states, pictures and sound must not change by one byte.
 *
 * Needs /rcade_link to be writable, or run it in a sandbox (bwrap) with a root of its own.
 * Script lines: "<frame> <buttons 1> <buttons 2>", held from that frame on.
 * Buttons: A 1, B 2, Select 4, Start 8, Right 16, Left 32, Up 64, Down 128, R 256, L 512.
 */
#include "libretro.h"
#include <chrono>
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <dlfcn.h>
#include <link.h>
#include <unistd.h>
#include <fstream>
#include <iterator>
#include <map>
#include <memory>
#include <random>
#include <set>
#include <sstream>
#include <string>
#include <vector>
typedef std::vector<uint8_t> Bytes;
static std::string want;
static int ctx = 0;
static uint32_t vh, ah; static unsigned W, HH; static std::vector<uint16_t> pic;
static unsigned pad[2];
static unsigned bpp = 2;   /* bytes a pixel: RGB565 unless the core asks for XRGB8888 */
static uint32_t fnv(const void *d, size_t n, uint32_t h = 2166136261u) { const uint8_t *p = (const uint8_t*)d; while (n--) h = (h ^ *p++) * 16777619u; return h; }
/* Step-mode input ring, as the patched RetroArch has it: cores that read it
 * themselves (cap32's keyboard, cores/patches/cap32.py part 2) find no keys. */
static int16_t rc_ring[64][4][24];
extern "C" void *rcade_input_ptr(void) { return rc_ring; }
extern "C" unsigned rcade_frame(void) { return 0; }
static void logcb(enum retro_log_level, const char *f, ...) { if (!getenv("LOG")) return; va_list a; va_start(a, f); vfprintf(stderr, f, a); va_end(a); }
static bool env(unsigned c, void *d) {
  switch (c) {
    case RETRO_ENVIRONMENT_SET_PIXEL_FORMAT: bpp = *(const int*)d == RETRO_PIXEL_FORMAT_XRGB8888 ? 4 : 2; return true;
    case RETRO_ENVIRONMENT_SET_GEOMETRY: return true;
    case RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY: case RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY:   /* SYSDIR: BIOS files (FBNeo: neogeo.zip) */
    { static char dir[4096];   /* a full-size buffer: FBNeo copies MAX_PATH bytes from it */
      snprintf(dir, sizeof dir, "%s", getenv("SYSDIR") ? getenv("SYSDIR") : "."); *(const char**)d = dir; return true; }
    case RETRO_ENVIRONMENT_GET_VARIABLE: {   /* OPTS="key=value;key=value" */
      auto *v = (retro_variable*)d; static std::string val; const char *o = getenv("OPTS"); if (!o || !v || !v->key) return false;
      std::string all = std::string(";") + o + ";", k = std::string(";") + v->key + "="; size_t at = all.find(k); if (at == std::string::npos) return false;
      at += k.size(); val = all.substr(at, all.find(';', at) - at); v->value = val.c_str(); return true; }
    case RETRO_ENVIRONMENT_GET_SAVESTATE_CONTEXT: if (d) *(int*)d = ctx; return true;
    case RETRO_ENVIRONMENT_GET_LOG_INTERFACE: ((retro_log_callback*)d)->log = logcb; return true;
  }
  return false;
}
static void video(const void *d, unsigned w, unsigned h, size_t pitch) { if (!d) { vh = 1; return; } W = w; HH = h; pic.resize(w * h * bpp / 2); vh = 2166136261u; for (unsigned y = 0; y < h; y++) { memcpy(&pic[y * w * bpp / 2], (const char*)d + y * pitch, w * bpp); vh = fnv(&pic[y * w * bpp / 2], w * bpp, vh); } }
static size_t audio(const int16_t *d, size_t n) { ah = fnv(d, n * 4, ah); return n; }
static void audio1(int16_t l, int16_t r) { int16_t d[2] = { l, r }; ah = fnv(d, 4, ah); }   /* cores that send one sample at a time (cap32) */
static void poll() {}
static int16_t input(unsigned port, unsigned, unsigned, unsigned id) {
  /* libretro ids: B 0, Y 1, Select 2, Start 3, Up 4, Down 5, Left 6, Right 7, A 8, X 9, L 10, R 11 */
  static const int m[] = { 2, 0, 4, 8, 64, 128, 32, 16, 1, 0, 512, 256 };
  return port < 2 && id < 12 && m[id] && (pad[port] & m[id]) ? 1 : 0;
}
struct Core {
  void *h;
#define F(n) decltype(&retro_##n) n;
#define ALL F(init) F(run) F(load_game) F(serialize) F(unserialize) F(serialize_size) F(reset) F(get_memory_data) F(get_memory_size) F(get_system_av_info) \
  F(set_environment) F(set_video_refresh) F(set_audio_sample_batch) F(set_audio_sample) F(set_input_poll) F(set_input_state)
  ALL
#undef F
  Bytes rom; retro_system_av_info av;
  Core(const std::string &so, const std::string &game) {   /* a private copy: dlopen shares one by path */
    static int n = 0; std::string t = "/tmp/mgba-core" + std::to_string(getpid()) + "-" + std::to_string(n++) + ".so"; { std::ifstream i(so, std::ios::binary); std::ofstream o(t, std::ios::binary); o << i.rdbuf(); }
    h = dlopen(t.c_str(), RTLD_NOW | RTLD_LOCAL); want = t; if (!getenv("KEEPSO")) remove(t.c_str()); if (!h) { puts(dlerror()); exit(1); }
#define F(n) n = (decltype(&retro_##n))dlsym(h, "retro_" #n);
    ALL
#undef F
    srand(1);   /* (Genesis Plus GX: a fresh process each time, as in a browser) */
    set_environment(env); set_video_refresh(video); set_audio_sample_batch(audio); if (set_audio_sample) set_audio_sample(audio1); set_input_poll(poll); set_input_state(input); init();
    std::ifstream f(game, std::ios::binary); rom.assign(std::istreambuf_iterator<char>(f), {});
    retro_game_info gi = { game.c_str(), rom.data(), rom.size(), nullptr };
    if (!load_game(&gi)) { puts("load failed"); exit(1); } get_system_av_info(&av);
  }
  Bytes save() { Bytes b(serialize_size(), 0); if (!serialize(b.data(), b.size())) { puts("save failed"); exit(1); } return b; }
  void load(const Bytes &b) { if (!unserialize(b.data(), b.size())) { puts("load state failed"); exit(1); } }
};
static Bytes slurp(const char *p) { std::ifstream f(p, std::ios::binary); return Bytes(std::istreambuf_iterator<char>(f), {}); }
static void ppm(const std::string &name) {
  FILE *f = fopen(name.c_str(), "wb"); fprintf(f, "P6\n%u %u\n255\n", W, HH);
  for (uint16_t p : pic) { uint8_t q[3] = { (uint8_t)(p >> 11 << 3), (uint8_t)((p >> 5 & 63) << 2), (uint8_t)((p & 31) << 3) }; fwrite(q, 1, 3, f); } fclose(f);
}

struct Seg { uintptr_t a; size_t n; };
static std::vector<Seg> segs; static uintptr_t sobase;
static int phdr_cb(struct dl_phdr_info *i, size_t, void *) {
  if (!i->dlpi_name || want != i->dlpi_name) return 0; sobase = i->dlpi_addr;
  for (int k = 0; k < i->dlpi_phnum; k++) { const ElfW(Phdr) &p = i->dlpi_phdr[k]; if (p.p_type == PT_LOAD && (p.p_flags & PF_W)) segs.push_back({ i->dlpi_addr + p.p_vaddr, p.p_memsz }); }
  return 0;
}
static Bytes grab() { Bytes b; for (auto &s : segs) b.insert(b.end(), (uint8_t*)s.a, (uint8_t*)s.a + s.n); return b; }
static const unsigned B[] = { 0, 1, 2, 16, 32, 128, 0, 64, 8 };
int main(int c, char **v) {
  std::mt19937 g(7); std::string mode = v[1];
  if (mode == "solo") {
    remove("/rcade_link"); int N = atoi(v[5]), bad = 0, bytes = 0;
    { Core a(v[2], v[4]), b(v[3], v[4]); Bytes keep;
      printf("state size %zu -> %zu%s\n", a.serialize_size(), b.serialize_size(), a.serialize_size() == b.serialize_size() ? "" : "  CHANGED");
      for (int i = 0; i < N; i++) { if (i % 9 == 0) pad[0] = i % 300 < 20 ? 8 : B[g() % 8];
        ah = 0; a.run(); uint32_t x = vh, y = ah; ah = 0; b.run(); Bytes p = a.save(), q = b.save();
        if (getenv("RCX1")) for (size_t k = 0x3D4; k < 0x3E0 && k < p.size(); k++) p[k] = q[k];   /* the new core's saved sound levels (old one: zeros) */
        bool ok = x == vh && y == ah && (getenv("PICONLY") || p == q);   /* PICONLY: states hold addresses (Genesis Plus GX) */
        if (p != q) for (size_t k = 0; k < p.size() && k < q.size(); k++) bytes += p[k] != q[k];
        if (i % 500 == 250) keep = a.save(); if (i % 500 == 499) { a.load(keep); b.load(keep); }   /* an old core's state in the new one */
        if (!ok && !bad++) printf("first difference at frame %d (picture %d, sound %d, state %d)\n", i, x != vh, y != ah, p != q); } }
    printf("solo: %d of %d frames differ (%d state bytes)\n", bad, N, bytes); return bad != 0;
  }
  if (mode == "guest") {   /* guest <core> <game> <boot frames> <frames> [guest boot frames]: a guest loads the host's state, then both run the same buttons */
    ctx = RETRO_SAVESTATE_CONTEXT_ROLLBACK_NETPLAY; { std::ofstream f("/rcade_netplay"); f << "1\n"; }
    int S = atoi(v[4]), N = atoi(v[5]), GB = c > 6 ? atoi(v[6]) : S; Core a(v[2], v[3]); if (getenv("GAP")) sleep(atoi(getenv("GAP"))); Core b(v[2], v[3]);
    if (getenv("KBDSYNC")) for (Core *k : { &a, &b }) { int32_t *kb = (int32_t*)k->get_memory_data(0x300); if (kb) kb[0] = 1; else { puts("no rcade_kbd"); return 1; } }   /* KBDSYNC: cap32's netplay keyboard mode */
    for (int i = 0; i < S; i++) { pad[0] = 0; a.run(); } for (int i = 0; i < GB; i++) { pad[0] = 0; b.run(); }
    Bytes s = a.save(); a.load(s); a.load(s); b.load(s); b.load(s); int bad = 0, first = -1, badv = 0; std::vector<char> mask; int rbs = 0;
    for (int i = 0; i < N; i++) { pad[0] = i % 300 < 20 ? 8 : B[(i / 7) % 9];
      Bytes x = a.save(), y = b.save(); if (getenv("RELOAD")) { a.load(x); a.load(x); b.load(y); b.load(y); }
      if (getenv("MASK") && i == 0) { mask.assign(x.size(), 0); for (size_t q = 0; q < x.size() && q < y.size(); q++) if (x[q] != y[q]) mask[q] = 1; }   /* pointers differ per copy of the .so */
      if (!mask.empty()) for (size_t q = 0; q < x.size() && q < y.size(); q++) if (mask[q]) y[q] = x[q];
      if (x != y) { if (first < 0) { first = i; if (getenv("DUMP")) for (size_t q = 0; q < x.size() && q < y.size(); q++) if (x[q] != y[q]) printf("  +0x%zx: %02x -> %02x\n", q, x[q], y[q]); } bad++; }
      if (getenv("RB") && (getenv("RBAT") ? (i >= atoi(getenv("RBAT")) && i < (getenv("RBTO") ? atoi(getenv("RBTO")) : atoi(getenv("RBAT")) + 1)) && i % 3 == 0 : i % 3 == 0)) { Bytes z = b.save(); int k = 1 + (i * 7) % 8; Bytes m0; if (getenv("MEMD")) { b.load(z); b.load(z); if (segs.empty()) dl_iterate_phdr(phdr_cb, nullptr); m0 = grab(); } for (int j = 0; j < k; j++) { uint16_t keep = pad[0]; pad[0] = B[(i + j) % 9]; b.run(); pad[0] = keep; } b.load(z); b.load(z); rbs++;
        if (!m0.empty()) { Bytes m1 = grab(); size_t off = 0; for (auto &sg : segs) { for (size_t q = 0; q < sg.n; q++) if (m0[off + q] != m1[off + q]) printf("%zx 1\n", sg.a - sobase + q); off += sg.n; } } }
      a.run(); uint32_t va = vh; b.run(); badv += va != vh; if (getenv("PICLIST") && va != vh) printf("pic %d\n", i); }   /* PICLIST: which frames' pictures differ */
    printf("guest (%d rollbacks): ", rbs); printf("states differ %d of %d (first %d), pictures %d\n", bad, N, first, badv); return bad != 0;
  }
  if (mode == "memdiff") {   /* memdiff <core> <game> <frames> <garbage frames> <rounds>: globals a load does not put back */
    ctx = RETRO_SAVESTATE_CONTEXT_ROLLBACK_NETPLAY; { std::ofstream f("/rcade_netplay"); f << "1\n"; }
    Core k(v[2], v[3]); dl_iterate_phdr(phdr_cb, nullptr); int N = atoi(v[4]), G = atoi(v[5]), R = c > 6 ? atoi(v[6]) : 20;
    std::map<size_t, int> hits;
    for (int i = 0; i < N; i++) { pad[0] = i % 300 < 20 ? 8 : B[g() % 8]; k.run(); }
    for (int r = 0; r < R; r++) {
      for (int i = 0; i < (getenv("STEP") ? atoi(getenv("STEP")) : 37); i++) { pad[0] = B[g() % 8]; k.run(); }
      Bytes s = k.save(); k.load(s); k.load(s); Bytes m0 = grab();
      for (int i = 0; i < G; i++) { pad[0] = B[g() % 9]; k.run(); }
      k.load(s); k.load(s); Bytes m1 = grab();
      size_t off = 0; for (auto &sg : segs) { for (size_t q = 0; q < sg.n; q++) if (m0[off + q] != m1[off + q]) hits[sg.a - sobase + q]++; off += sg.n; }
    }
    for (auto &h : hits) printf("%zx %d\n", h.first, h.second); return 0;
  }
  { std::ofstream f("/rcade_netplay"); f << "1\n"; }   /* a sync game, as the page sets it up */
  if (mode == "play") {   /* play <core> <game1> <game2> <state in|-> <script> <frames> <shot prefix> <state out>: a few screens at a time */
    { std::ofstream f("/rcade_netplay"); f << "1\n"; } if (getenv("NOSTEP")) remove("/rcade_netplay");   /* NOSTEP: not a sync game */
    if (getenv("NOLINK")) remove("/rcade_link"); else { std::ofstream f("/rcade_link"); f << v[4] << "\n1765500000\n"; }   /* NOLINK: one machine */
    ctx = RETRO_SAVESTATE_CONTEXT_ROLLBACK_NETPLAY; Core k(v[2], v[3]); int32_t *ctl = (int32_t*)k.get_memory_data(0x210); static int32_t none[3]; if (!ctl) ctl = none; ctl[0] = 2; ctl[1] = 3;
    if (getenv("VIEW")) ctl[0] = atoi(getenv("VIEW"));   /* 0 / 1: one machine's screen, as a player's page shows it */
    if (std::string(v[5]) != "-") { Bytes s = slurp(v[5]); k.load(s); if (getenv("LOAD2")) k.load(s); }   /* LOAD2: twice, as sync.js does */
    int N = atoi(v[7]); std::map<int, std::pair<unsigned, unsigned>> at; std::set<int> sh, rs; std::ifstream f(v[6]); std::string line;
    while (std::getline(f, line)) { std::istringstream l(line); int fr; std::string a; unsigned b2; if (!(l >> fr >> a)) continue; if (a == "shot") { sh.insert(fr); continue; } if (a == "reset") { rs.insert(fr); continue; } l >> b2; at[fr] = { (unsigned)std::stoul(a), b2 }; }
    for (int i = 0; i < N; i++) { if (rs.count(i)) k.reset(); auto e = at.find(i); if (e != at.end()) { pad[0] = e->second.first; pad[1] = e->second.second; } if (getenv("EVERY")) { Bytes s = k.save(); k.load(s); k.load(s); }   /* EVERY: save + load twice each frame, as step mode does */
      k.run(); if (sh.count(i) || i == N - 1) ppm(std::string(v[8]) + "-" + std::to_string(i) + ".ppm"); }
    Bytes st = k.save(); std::ofstream o(v[9], std::ios::binary); o.write((const char*)st.data(), st.size()); return 0;
  }
  { std::ofstream f("/rcade_netplay"); f << "1\n"; }   /* a sync game, as the page sets it up */
  if (getenv("NOLINK")) remove("/rcade_link"); else { std::ofstream f("/rcade_link"); f << v[4] << "\n1765500000\n"; }   /* NOLINK: one machine, the same rewinds */
  int N = atoi(v[6]), from = atoi(v[7]); std::string shot = c > 8 ? v[8] : ""; ctx = RETRO_SAVESTATE_CONTEXT_ROLLBACK_NETPLAY;
  std::vector<std::pair<unsigned, unsigned>> in(N); std::set<int> shots;
  { std::ifstream f(v[5]); std::string line; std::map<int, std::pair<unsigned, unsigned>> at;
    while (std::getline(f, line)) { std::istringstream l(line); int fr; std::string a; unsigned b2; if (!(l >> fr >> a)) continue; if (a == "shot") { shots.insert(fr); continue; } l >> b2; at[fr] = { (unsigned)std::stoul(a), b2 }; }
    unsigned x = 0, y = 0; for (int i = 0; i < N; i++) { auto e = at.find(i); if (e != at.end()) { x = e->second.first; y = e->second.second; } if (i >= from && i % 5 == 0) { x = B[g() % 9]; y = B[g() % 9]; } in[i] = { x, y }; } }
  if (shots.empty() && !shot.empty()) for (int k = 1; k <= 6; k++) shots.insert(N * k / 6 - 1);
  std::map<std::string, int> fields; std::vector<Bytes> ref(N + 1); std::vector<uint32_t> refv(N);
  std::unique_ptr<Core> one;   /* SAMECORE: both passes in one loaded core (states holding addresses, as Genesis Plus GX's do) */
  for (int pass = 0; pass < 2; pass++) {
    if (!one || !getenv("SAMECORE")) one.reset(new Core(v[2], v[3])); Core &k = *one;
    if (pass && getenv("SAMECORE")) { k.load(ref[0]); k.load(ref[0]); }
    int32_t *ctl = (int32_t*)k.get_memory_data(0x210); if (!ctl && !getenv("NOLINK")) { puts("no link"); return 1; } if (ctl) { ctl[0] = 2; ctl[1] = 3; }
    size_t s1 = k.get_memory_size(0x220), s2 = k.get_memory_size(0x221), o1 = k.get_memory_size(0x222), o2 = k.get_memory_size(0x223);
    if (!ctl) { s1 = o1 = o2 = k.serialize_size(); s2 = 0; }
    if (c > 10 && !(pass && getenv("SAMECORE"))) {   /* players' own saves, put in as the page does: then both machines restart */
      for (int m = 0; m < 2; m++) { Bytes s = slurp(v[9 + m]); size_t n = k.get_memory_size(m ? 0x100 : 0); uint8_t *p = (uint8_t*)k.get_memory_data(m ? 0x100 : 0);
        if (p && n) memcpy(p, s.data(), std::min(n, s.size())); }
      k.reset();
    }
    if (getenv("START") && !(pass && getenv("SAMECORE"))) k.load(slurp(getenv("START")));   /* go on from a state (play mode's) */
    auto where = [&](size_t q) -> std::string {
      if (q < s1) return "machine 1 @" + std::to_string(q / 0x400) + "K"; if (q < o1) return "machine 2 @" + std::to_string((q - s1) / 0x400) + "K";
      if (q < o2) return "save 1"; if (q < o2 + (o2 - o1)) return "save 2"; return "cable";
    };
    int snapn = 0;   /* NORELOAD: as the page does by default, a load only every 60th snapshot */
    auto snap = [&] { Bytes s = k.save(); if (getenv("NORELOAD") && snapn++ % 60 != 1) return s; k.load(s); k.load(s); return k.save(); };   /* compared in loaded form, like the fingerprints */
    int rb = 0, bad = 0, badv = 0, first = -1; auto t0 = std::chrono::steady_clock::now();
    if (!pass) printf("state %zu KB (machines %zu + %zu), save memory %zu + %zu bytes, picture up to %ux%u\n", k.serialize_size() / 1024, s1, s2, k.get_memory_size(0), k.get_memory_size(0x100), k.av.geometry.max_width, k.av.geometry.max_height);
    for (int i = 0; i < N; i++) {
      Bytes s = snap();
      bool rewound = pass && g() % 3 == 0 && !getenv("NORW") && i >= (getenv("RWFROM") ? atoi(getenv("RWFROM")) : 0);   /* NORW: a second straight run (is a fresh core alike?) */
      if (rewound) { int d = 1 + g() % 8; for (int j = 0; j < d; j++) { snap(); pad[0] = B[g() % 9]; pad[1] = B[g() % 9]; if (getenv("RWQUIET")) pad[0] = pad[1] = 0; k.run(); }   /* RWQUIET: no buttons in thrown-away frames */ k.load(s); k.load(s); rb++; s = snap(); }
      if (!pass) ref[i] = s; else if (s != ref[i]) { if (first < 0 || (getenv("DUMPALL") && i < first + atoi(getenv("DUMPALL")))) { if (first < 0) first = i; if (getenv("DUMP")) for (size_t q = 0; q < s.size(); q++) if (s[q] != ref[i][q]) printf("  frame %d: %s +0x%zx (at 0x%zx): %02x -> %02x\n", i, where(q).c_str(), q < s1 ? q : q < o1 ? q - s1 : q < o2 + (o2 - o1) ? q : q - o2 - (o2 - o1), q, ref[i][q], s[q]); } bad++; for (size_t q = 0; q < s.size(); q++) if (s[q] != ref[i][q]) fields[where(q)]++; }
      pad[0] = in[i].first; pad[1] = in[i].second; k.run();
      if (!pass) refv[i] = vh; else if (!rewound && vh != refv[i]) badv++;
      if (!pass && !shot.empty() && shots.count(i)) ppm(shot + "-" + std::to_string(i) + ".ppm");
    }
    if (!pass) printf("%.3f ms a frame, snapshot included\n", std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count() / N);
    else { printf("%d rewinds; states that differ: %d of %d (first %d), pictures: %d\n", rb, bad, N, first, badv); for (auto &e : fields) printf("  %s: %d bytes\n", e.first.c_str(), e.second); return bad || badv; }
    if (!pass && getenv("STATEOUT")) { const Bytes &w = ref[atoi(getenv("STATEAT"))]; std::ofstream o(getenv("STATEOUT"), std::ios::binary); o.write((const char*)w.data(), w.size()); }   /* a reference state, for field maps */
    if (getenv("ONCE")) return 0;
  }
}
