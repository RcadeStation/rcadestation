// Sound Test VGM engine: plays VGM files whose sound chips libgme doesn't have (arcade, NES,
// Game Boy, PC Engine, computers…). RcadeStation's own code (GPL-3.0); the chip emulators it
// drives keep their own licences (ymfm: BSD-3; MAME/Furnace cores: BSD-3 / GPL-2+ / zlib).
#pragma once
#include <stdint.h>
#include <string>
#include <vector>

namespace rvgm {

constexpr int VGM_RATE = 44100;
constexpr int MAX_VOICES = 32;   // scopes + mute mask (a 32-bit int on the JS side)

// One emulated chip. It runs at its own rate; Native (below) brings it to 44.1 kHz.
struct Chip {
	std::string name;            // "YM2151"
	std::vector<std::string> voice;  // short channel names for the scopes: "FM1", "PCM3"…
	float gain = 1.0f;           // mixing level (chips differ wildly in loudness)
	virtual ~Chip() {}
	virtual void reset() {}
	virtual void write(int port, int reg, int data) = 0;               // register write
	virtual void block(int type, uint32_t total, uint32_t start, const uint8_t* d, uint32_t n) {}  // ROM/RAM data
	virtual void ram(uint32_t addr, const uint8_t* d, uint32_t n) {}   // RAM write (0x68, 0xC0-…)
	// render n samples at 44.1 kHz: adds the mix into L/R, and each voice's mono signal into
	// vo[v] (if vo) for the scopes. mute: bit v = voice v silenced in the mix.
	virtual void render(int n, float* L, float* R, float** vo, uint64_t mute) = 0;
};

// Base for chips that make one sample at a time at their native rate: keeps the previous and
// next native sample of every voice and interpolates linearly to 44.1 kHz.
struct Native : Chip {
	double rate = VGM_RATE;      // native sample rate
	double pos = 1.0;            // 0..1 between prev and next
	std::vector<float> pl, pr, nl, nr;   // prev / next per voice
	void setup(double native_rate, int voices);
	// make one native sample: per-voice stereo into l[v], r[v]
	virtual void one(float* l, float* r) = 0;
	void render(int n, float* L, float* R, float** vo, uint64_t mute) override;
};

struct Player {
	std::vector<uint8_t> data;
	uint32_t version = 0, total = 0, loop_off = 0, loop_samples = 0, data_off = 0, rate_hint = 0;
	std::vector<Chip*> chips;
	std::vector<int> chip_voice0;          // first voice index of each chip
	std::vector<std::string> voice_names;  // "FM1"… or "FM1·2" for a second chip
	std::vector<std::string> unsupported;  // chips in the file we can't play
	// data blocks kept for the DAC stream commands (0x90-0x95)
	struct Block { uint8_t type; uint32_t off, len; };
	std::vector<Block> blocks;
	struct Stream { int chip = -1; int port = 0, reg = 0; int step = 1, base = 0; uint8_t bank = 0;
		uint32_t freq = 0; bool on = false; uint32_t pos = 0, left = 0; double acc = 0; int mode = 0; uint32_t start = 0, len = 0; };
	Stream streams[256];
	uint32_t pcm_bank_pos = 0;             // YM2612 DAC (0x8n) read position in block type 0

	// playback
	uint32_t pc = 0;          // command position
	int64_t wait = 0;         // samples until the next command
	uint64_t played = 0;      // samples rendered (44.1 kHz)
	int loops = 0;            // times we went back to the loop point
	bool ended = false;
	uint64_t mute = 0;
	float master = 0.5f;      // headroom for several chips, times the file's volume modifier
	// fade
	int64_t fade_start = -1, fade_len = 0;

	~Player();
	bool open(const uint8_t* d, size_t n, std::string& err);
	void restart();
	// render n samples at 44.1 kHz (L, R) plus per-voice mono (vo[v][i]) if vo
	void render(int n, float* L, float* R, float** vo);
	void seek_samples(uint64_t s);
	int voices() const { return (int)voice_names.size(); }

	// internals
	void run_commands();
	void stream_tick(int n);
	Chip* chip_for(int type, int second);
	std::vector<std::pair<int, Chip*>> by_type;   // (type*2+second, chip)
	void add(int type, int second, Chip* c);
};

// chip factories (chips_*.cpp); return nullptr if not built in
Chip* make_chip(int type, uint32_t clock, const uint8_t* header, uint32_t header_len);
Chip* make_pcm_chip(int type, uint32_t clock, const uint8_t* header, uint32_t header_len);   // chips_pcm.cpp
Chip* make_blip_chip(int type, uint32_t clock, const uint8_t* header, uint32_t header_len);  // chips_blip.cpp
Chip* make_more_chip(int type, uint32_t clock, const uint8_t* header, uint32_t header_len);  // chips_more.cpp
Chip* make_mame_chip(int type, uint32_t clock, const uint8_t* header, uint32_t header_len);  // chips_mame.cpp

}  // namespace rvgm
