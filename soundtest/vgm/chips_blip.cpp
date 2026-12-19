// Sound Test VGM engine: console chips. NES (+FDS), Game Boy, PC Engine and Atari Pokey use
// libgme's own sound units (LGPL, already in st.wasm), one Blip_Buffer per channel so every
// channel can be shown and muted on its own. WonderSwan (asie's core, zlib) and Seta X1-010
// (cam900's vgsound_emu, zlib) come from Furnace's tree.
#include <string.h>
#include <string>
#include <vector>
#include <memory>
#include <array>
#include <algorithm>
#include "vgm.h"

#include "Blip_Buffer.h"
#include "Nes_Apu.h"
#include "Nes_Fds_Apu.h"
#include "Gb_Apu.h"
#include "Hes_Apu.h"
#include "Sap_Apu.h"
#include "swan.h"
#include "x1_010/x1_010.hpp"

namespace rvgm {

// ---------------------------------------------------------------- Blip-based base
struct BlipChip : Chip {
	long clock;
	std::vector<std::unique_ptr<Blip_Buffer>> c, l, r;   // per voice: centre (+ left/right when stereo)
	bool stereo = false;
	std::vector<blip_sample_t> tmp;
	virtual void apu_end(blip_time_t t) = 0;
	void make(const std::vector<std::string>& names, bool st, long clk) {
		voice = names; stereo = st; clock = clk;
		auto mk = [&]() { auto b = std::make_unique<Blip_Buffer>(); b->set_sample_rate(VGM_RATE, 100); b->clock_rate(clk); b->bass_freq(16); return b; };
		for (size_t i = 0; i < names.size(); i++) { c.push_back(mk()); if (st) { l.push_back(mk()); r.push_back(mk()); } }
	}
	void clear() { for (auto& b : c) b->clear(); for (auto& b : l) b->clear(); for (auto& b : r) b->clear(); }
	int readv(Blip_Buffer* b, int n, float* out) {
		if ((int)tmp.size() < n) tmp.resize(n);
		long got = b->read_samples(tmp.data(), n);
		for (long i = 0; i < n; i++) out[i] = i < got ? tmp[i] : (got ? tmp[got - 1] : 0);
		return (int)got;
	}
	void render(int n, float* L, float* R, float** vo, uint64_t mute) override {
		const blip_time_t t = c[0]->count_clocks(n);
		apu_end(t);
		for (auto& b : c) b->end_frame(t);
		for (auto& b : l) b->end_frame(t);
		for (auto& b : r) b->end_frame(t);
		std::vector<float> a(n), bl(n), br(n);
		const float g = gain / 32768.f;
		for (size_t v = 0; v < c.size(); v++) {
			readv(c[v].get(), n, a.data());
			if (stereo) { readv(l[v].get(), n, bl.data()); readv(r[v].get(), n, br.data()); }
			const bool on = !(mute >> v & 1);
			for (int i = 0; i < n; i++) {
				const float lv = (a[i] + (stereo ? bl[i] : 0)) * g, rv = (a[i] + (stereo ? br[i] : 0)) * g;
				if (vo) vo[v][i] += (lv + rv) * 0.5f;
				if (on) { L[i] += lv; R[i] += rv; }
			}
		}
	}
};

// ---------------------------------------------------------------- NES APU (+ Famicom Disk System)
struct ChipNES : BlipChip {
	Nes_Apu apu; Nes_Fds_Apu fds; bool has_fds; uint8_t mem[0x10000];
	static int dmc_read(void* p, nes_addr_t a) { return ((ChipNES*)p)->mem[a & 0xFFFF]; }
	ChipNES(uint32_t raw) : has_fds(raw >> 31) {
		std::vector<std::string> n = {"SQ1", "SQ2", "TRI", "NOISE", "DMC"};
		if (has_fds) n.push_back("FDS");
		make(n, false, raw & 0x3FFFFFFF);
		gain = 2.0f;
		reset();
	}
	void reset() override {
		memset(mem, 0, sizeof mem); clear();
		apu.dmc_reader(dmc_read, this); apu.reset(false); apu.volume(1.0);
		for (int i = 0; i < 5; i++) apu.osc_output(i, c[i].get());
		if (has_fds) { fds.reset(); fds.volume(1.0); fds.osc_output(0, c[5].get()); }
	}
	void write(int, int reg, int d) override {
		if (reg < 0x20) { if (reg != 0x14 && reg != 0x16) apu.write_register(0, 0x4000 + reg, d); }
		else if (!has_fds) return;
		else if (reg == 0x3F) fds.write(0, 0x4023, d);
		else if (reg < 0x40) fds.write(0, 0x4080 + (reg - 0x20), d);
		else fds.write(0, 0x4040 + (reg - 0x40), d);
	}
	void block(int, uint32_t, uint32_t start, const uint8_t* d, uint32_t n) override { ram(start, d, n); }
	void ram(uint32_t a, const uint8_t* d, uint32_t n) override { for (uint32_t i = 0; i < n && a + i < 0x10000; i++) mem[a + i] = d[i]; }
	void apu_end(blip_time_t t) override { apu.end_frame(t); if (has_fds) fds.end_frame(t); }
};

// ---------------------------------------------------------------- Game Boy
struct ChipGB : BlipChip {
	Gb_Apu apu;
	ChipGB(uint32_t clk) { make({"SQ1", "SQ2", "WAVE", "NOISE"}, true, clk & 0x3FFFFFFF); gain = 1.2f; reset(); }
	void reset() override {
		clear(); apu.reset(); apu.volume(1.0);
		for (int i = 0; i < 4; i++) apu.osc_output(i, c[i].get(), l[i].get(), r[i].get());
	}
	void write(int, int reg, int d) override { apu.write_register(0, 0xFF10 + reg, d); }
	void apu_end(blip_time_t t) override { apu.end_frame(t); }
};

// ---------------------------------------------------------------- PC Engine (HuC6280)
struct ChipHuC : BlipChip {
	Hes_Apu apu;
	// libgme's unit counts time in CPU clocks, twice the PSG clock the VGM header gives
	ChipHuC(uint32_t clk) { make({"CH1", "CH2", "CH3", "CH4", "CH5", "CH6"}, true, (clk & 0x3FFFFFFF) * 2); gain = 1.0f; reset(); }
	void reset() override {
		clear(); apu.reset(); apu.volume(1.0);
		for (int i = 0; i < 6; i++) apu.osc_output(i, c[i].get(), l[i].get(), r[i].get());
	}
	void write(int, int reg, int d) override { apu.write_data(0, 0x800 + (reg & 15), d); }
	void apu_end(blip_time_t t) override { apu.end_frame(t); }
};

// ---------------------------------------------------------------- Atari Pokey
struct ChipPokey : BlipChip {
	Sap_Apu_Impl impl; Sap_Apu apu;
	ChipPokey(uint32_t clk) { make({"CH1", "CH2", "CH3", "CH4"}, false, clk & 0x3FFFFFFF); gain = 2.0f; reset(); }
	void reset() override {
		clear(); impl.volume(1.0); apu.reset(&impl);
		for (int i = 0; i < 4; i++) apu.osc_output(i, c[i].get());
	}
	void write(int, int reg, int d) override { apu.write_data(0, 0xD200 + (reg & 15), d); }
	void apu_end(blip_time_t t) override { apu.end_frame(t); }
};

// ---------------------------------------------------------------- WonderSwan
struct ChipSwan : Native {
	swan_sound_t snd; uint8_t iram[0x4000]; uint32_t clock; float dc[5][2];
	ChipSwan(uint32_t clk) : clock(clk) { voice = {"CH1", "CH2", "CH3", "CH4", "VOICE"}; gain = 1.0f / 255.f * 0.5f; reset(); }
	void reset() override { swan_sound_init(&snd, true); memset(iram, 0, sizeof iram); memset(dc, 0, sizeof dc); setup(clock / 128.0, 5); }
	void wave() { memcpy(snd.wave_ram, iram + ((snd.wave_address << 6) & 0x3FC0), 64); }
	void write(int port, int reg, int d) override {
		if (port == 1) { iram[reg & 0x3FFF] = d; wave(); return; }
		swan_sound_out(&snd, 0x80 | (reg & 0x7F), d);
		if ((reg & 0x7F) == 0x0F) wave();
	}
	void one(float* l, float* r) override {
		swan_sound_tick(&snd, 128); swan_sound_sample(&snd);
		for (int c = 0; c < 4; c++) {
			// outputs are unsigned: a slow DC blocker centres each channel for the mix and scopes
			float x = snd.ch_output_left[c], y = snd.ch_output_right[c];
			dc[c][0] += (x - dc[c][0]) * 0.001f; dc[c][1] += (y - dc[c][1]) * 0.001f;
			l[c] = x - dc[c][0]; r[c] = y - dc[c][1];
		}
		l[4] = snd.hyper_output_left / 128.f; r[4] = snd.hyper_output_right / 128.f;
	}
};

// ---------------------------------------------------------------- Seta X1-010
struct MemX1 : vgsound_emu::vgsound_emu_mem_intf {
	std::vector<uint8_t> rom;
	u8 read_byte(u32 a) override { return a < rom.size() ? rom[a] : 0; }
};
struct ChipX1 : Native {
	MemX1 mem; x1_010_core dev{mem}; uint32_t clock;
	ChipX1(uint32_t clk) : clock(clk) { for (int i = 1; i <= 16; i++) voice.push_back("CH" + std::to_string(i)); gain = 1.0f / 32768.f * 4.25f; reset(); }
	void reset() override { dev.reset(); setup(clock / 512.0, 16); }
	void write(int, int reg, int d) override { dev.ram_w(reg & 0x1FFF, d); }
	void block(int, uint32_t total, uint32_t start, const uint8_t* d, uint32_t n) override {
		if (mem.rom.size() < total) mem.rom.resize(total, 0);
		if (start + n > mem.rom.size()) mem.rom.resize(start + n, 0);
		memcpy(mem.rom.data() + start, d, n);
	}
	void one(float* l, float* r) override { dev.tick(); for (int v = 0; v < 16; v++) { l[v] = dev.voice_out(v, 0); r[v] = dev.voice_out(v, 1); } }
};

Chip* make_blip_chip(int type, uint32_t raw, const uint8_t* h, uint32_t hlen) {
	switch (type) {
		case 30: return new ChipNES(raw);                    // NES APU (bit 31: FDS)
		case 29: return new ChipGB(raw);                     // GB DMG
		case 38: return new ChipHuC(raw);                    // HuC6280
		case 41: return new ChipPokey(raw);                  // Pokey
		case 45: return new ChipSwan(raw & 0x3FFFFFFF);      // WonderSwan
		case 51: return new ChipX1(raw & 0x3FFFFFFF);        // X1-010
	}
	return make_more_chip(type, raw, h, hlen);
}

}  // namespace rvgm
