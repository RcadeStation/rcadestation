// Sound Test VGM engine: Namco C140 / C219 (cam900's core, zlib), Philips SAA1099 (MAME, BSD-3)
// and the Virtual Boy VSU (Mednafen, GPL-2+), all from Furnace's tree. Furnace's dispatch.h and
// blip_buf.h are replaced by small stand-ins in fstub/.
#include <string.h>
#include <string>
#include <vector>
#include "vgm.h"

#include "c140_c219.h"
#define private public
#include "saa1099.h"
#include "vsu.h"
#undef private

namespace rvgm {

static std::vector<std::string> names(const char* p, int n) {
	std::vector<std::string> v; for (int i = 1; i <= n; i++) v.push_back(p + std::to_string(i)); return v;
}

// ---------------------------------------------------------------- Namco C140 (System 2 / 21)
// The VGM's ROM (block 0x8D) holds one byte per sample: the top byte of the core's 16-bit word.
struct ChipC140 : Native {
	c140_t c{}; std::vector<short> mem; uint32_t clock; int bank_type;
	ChipC140(uint32_t clk, int type) : mem(0x200000, 0), clock(clk), bank_type(type) {
		voice = names("PCM", 24); gain = 1.0f / 32768.f * 2.7f;
		c140_init(&c); c.sample_mem = mem.data(); reset();
	}
	void reset() override { c140_reset(&c); c140_bank_type(&c, bank_type); setup(clock / 288.0, 24); }
	void write(int, int reg, int d) override { c140_write(&c, reg & 0x1FF, d); }
	void block(int, uint32_t, uint32_t start, const uint8_t* d, uint32_t n) override {
		for (uint32_t i = 0; i < n && start + i < mem.size(); i++) mem[start + i] = (short)(d[i] << 8);
	}
	void one(float* l, float* r) override {
		c140_tick(&c, 1);
		for (int v = 0; v < 24; v++) { l[v] = c.voice[v].lout / 1024.f; r[v] = c.voice[v].rout / 1024.f; }
	}
};

// ---------------------------------------------------------------- Namco C219 (NA-1 / NA-2)
struct ChipC219 : Native {
	c219_t c{}; std::vector<signed char> mem; uint32_t clock;
	ChipC219(uint32_t clk) : mem(0x80000, 0), clock(clk) {
		voice = names("PCM", 16); gain = 1.0f / 32768.f * 2.8f;
		c219_init(&c); c.sample_mem = mem.data(); reset();
	}
	void reset() override { c219_reset(&c); setup(clock / 288.0, 16); }
	void write(int, int reg, int d) override { c219_write(&c, reg & 0x1FF, d); }
	void block(int, uint32_t, uint32_t start, const uint8_t* d, uint32_t n) override {
		if (start >= mem.size()) return; if (start + n > mem.size()) n = mem.size() - start;
		memcpy(mem.data() + start, d, n);
	}
	void one(float* l, float* r) override {
		c219_tick(&c, 1);
		for (int v = 0; v < 16; v++) { l[v] = c.voice[v].lout / 1024.f; r[v] = c.voice[v].rout / 1024.f; }
	}
};

// ---------------------------------------------------------------- Philips SAA1099 (SAM Coupé…)
// The core steps every 32 clocks; Sound Test averages 4 steps per native sample (clock/128).
struct ChipSAA : Native {
	saa1099_device dev; DivDispatchOscBuffer ob[6]; DivDispatchOscBuffer* obp[6]; uint32_t clock; float dc[6][2];
	ChipSAA(uint32_t clk) : clock(clk) {
		voice = {"SQ1", "SQ2", "SQ3", "SQ4", "SQ5", "SQ6"}; gain = 2.0f / 32768.f;
		for (int i = 0; i < 6; i++) obp[i] = &ob[i];
		reset();
	}
	void reset() override { dev = saa1099_device(); dev.device_start(); memset(dc, 0, sizeof dc); setup(clock / 128.0, 6); }
	void write(int, int reg, int d) override { dev.control_w(reg & 0x1F); dev.data_w(d); }
	void one(float* l, float* r) override {
		for (int v = 0; v < 6; v++) l[v] = r[v] = 0;
		short ol, or_; short* outs[2] = {&ol, &or_};
		for (int k = 0; k < 4; k++) {
			for (int v = 0; v < 6; v++) { ob[v].needle = 0; ob[v].data[0] = 0; }
			dev.sound_stream_update(outs, 1, obp);
			if (!dev.m_all_ch_enable) continue;
			for (int v = 0; v < 6; v++) if (ob[v].data[0]) {
				auto& ch = dev.m_channels[v];
				l[v] += ch.amplitude[0] * ch.envelope[0] / 16;
				r[v] += ch.amplitude[1] * ch.envelope[1] / 16;
			}
		}
		// square waves are 0 / +amplitude: a slow DC blocker centres each channel
		for (int v = 0; v < 6; v++) {
			l[v] *= 0.25f; r[v] *= 0.25f;
			dc[v][0] += (l[v] - dc[v][0]) * 0.0005f; dc[v][1] += (r[v] - dc[v][1]) * 0.0005f;
			l[v] -= dc[v][0]; r[v] -= dc[v][1];
		}
	}
};

// ---------------------------------------------------------------- Virtual Boy VSU
// Outputs a sample every 120 clocks (5 MHz / 120 ≈ 41.7 kHz); waves are unsigned, so a slow DC
// blocker centres each channel.
struct ChipVSU : Native {
	VSU dev; uint32_t clock; float dc[6][2];
	ChipVSU(uint32_t clk) : clock(clk) {
		voice = {"WAVE1", "WAVE2", "WAVE3", "WAVE4", "SWEEP", "NOISE"}; gain = 1.93f / 4096.f;
		static DivDispatchOscBuffer ob[6]; for (int i = 0; i < 6; i++) dev.oscBuf[i] = &ob[i];
		reset();
	}
	void reset() override { dev.Power(); memset(dc, 0, sizeof dc); setup(clock / 120.0, 6); }
	void write(int, int reg, int d) override { dev.Write(0, (unsigned)reg << 2, d); }
	void one(float* l, float* r) override {
		dev.EndFrame(120);
		for (int v = 0; v < 6; v++) {
			float x = 0, y = 0;
			if (dev.IntlControl[v] & 0x80) { x = dev.last_output[v][0]; y = dev.last_output[v][1]; }
			dc[v][0] += (x - dc[v][0]) * 0.001f; dc[v][1] += (y - dc[v][1]) * 0.001f;
			l[v] = x - dc[v][0]; r[v] = y - dc[v][1];
		}
	}
};

Chip* make_more_chip(int type, uint32_t raw, const uint8_t* h, uint32_t hlen) {
	const uint32_t clk = raw & 0x3FFFFFFF;
	switch (type) {
		case 39: {                                           // C140 (header 0x96: 0 System 2, 1 System 21, 2 C219)
			const int t = hlen > 0x96 ? h[0x96] : 0;
			if (t == 2) { auto c = new ChipC219(clk); c->name = "C219"; return c; }
			return new ChipC140(clk, t == 1 ? 1 : 0);
		}
		case 47: return new ChipSAA(clk);                    // SAA1099
		case 46: return new ChipVSU(clk);                    // VSU
	}
	return make_mame_chip(type, raw, h, hlen);
}

}  // namespace rvgm
