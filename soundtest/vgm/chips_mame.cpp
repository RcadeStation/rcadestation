// Sound Test VGM engine: arcade/computer PCM chips from MAME's src/devices/sound (BSD-3-Clause):
// Namco C352, Konami K054539, Sega/Yamaha MultiPCM (YMW-258-F on the GEW core), NEC uPD7759,
// Ensoniq ES5503 and Yamaha YMF271 (OPX). MAME's device framework is replaced by the small
// stand-in in mame/emu.h; mame/patch.py adds per-channel output (st_vo…) to each core so the
// scopes can show and mute every channel.
#include <string.h>
#include <deque>
#include <string>
#include <vector>
#include "vgm.h"

#include "emu.h"   // ends with "#define private public": the wrappers read the cores' state
#include "c352.h"
#include "k054539.h"
#include "multipcm.h"
#include "upd7759.h"
#include "es5503.h"
#include "ymf271.h"

namespace rvgm {

static std::vector<std::string> names(const char* p, int n) {
	std::vector<std::string> v; for (int i = 1; i <= n; i++) v.push_back(p + std::to_string(i)); return v;
}
static const machine_config MC{};

// One native sample of a MAME device: run its stream for one sample.
template<class D> static void step(D& d) { d.m_st->begin(1); d.sound_stream_update(*d.m_st); }
template<class D> static void start(D& d) { d.device_start(); d.device_reset(); }

// ---------------------------------------------------------------- Namco C352 (System 22/FL/NB/ND…)
// VGM clock with header 0xD6 = clock divider / 4 (288 when unset).
struct ChipC352 : Native {
	c352_device d;
	ChipC352(uint32_t clk, int div) : d(MC, "st", nullptr, clk, div) {
		voice = names("PCM", 32); gain = 1.0f / (8 * 32768.f) * 2.0f;
		start(d); setup((double)clk / div, 32);
	}
	void reset() override { d.device_reset(); }
	void write(int, int reg, int data) override { d.write(reg, data, 0xFFFF); }
	void block(int, uint32_t total, uint32_t start_, const uint8_t* p, uint32_t n) override { d.st_put(total, start_, p, n); }
	void one(float* l, float* r) override {
		step(d);
		for (int v = 0; v < 32; v++) { l[v] = d.st_vo[v][0]; r[v] = d.st_vo[v][1]; }
	}
};

// ---------------------------------------------------------------- Konami K054539 (GX, Mystic Warriors…)
// 8 PCM channels; the reverb is shown as its own channel (the rest of the mix).
struct ChipK539 : Native {
	k054539_device d;
	ChipK539(uint32_t clk, int flags) : d(MC, "st", nullptr, clk < 1000000 ? clk * 384 : clk) {
		voice = names("PCM", 8); voice.push_back("ECHO"); gain = 2.2f;
		start(d); d.init_flags(flags); setup(d.clock() / 384.0, 9);
	}
	void reset() override { d.device_reset(); }
	void write(int, int reg, int data) override { d.write(reg, data); }
	void block(int, uint32_t total, uint32_t start_, const uint8_t* p, uint32_t n) override { d.st_put(total, start_, p, n); }
	void one(float* l, float* r) override {
		if (!(d.m_regs[0x22f] & 1)) { for (int v = 0; v < 9; v++) l[v] = r[v] = 0; return; }   // chip disabled
		step(d);
		float sl = 0, sr = 0;
		for (int v = 0; v < 8; v++) { l[v] = (float)(d.st_vo[v][0] / 32768.0); r[v] = (float)(d.st_vo[v][1] / 32768.0); sl += l[v]; sr += r[v]; }
		l[8] = d.m_st->out[0] - sl; r[8] = d.m_st->out[1] - sr;
	}
};

// ---------------------------------------------------------------- Sega MultiPCM (Model 1/2, System 32, Multi 32)
struct ChipMPCM : Native {
	multipcm_device d;
	ChipMPCM(uint32_t clk) : d(MC, "st", nullptr, clk) {
		voice = names("PCM", 28); gain = 0.5f / 32768.f;
		start(d); setup(clk / 224.0, 28);
	}
	void reset() override { d.device_reset(); }
	void write(int port, int reg, int data) override {
		if (port == 0) { d.write(reg, data); return; }
		// 0xC3: bank select (Sega Model 1: 1 MB banks; System 32 / Multi 32: two 512 KB banks)
		const int mask = reg & 3, v = data & 0xFF;
		d.st_sega = true;
		if (mask == 3 && !(v & 8)) { d.st_bank[0] = (uint32_t)(v / 16) << 20; d.st_bank[1] = d.st_bank[0] | 0x80000; }
		else { if (mask & 2) d.st_bank[0] = (uint32_t)(v / 8) << 19; if (mask & 1) d.st_bank[1] = (uint32_t)(v / 8) << 19; }
	}
	void block(int, uint32_t total, uint32_t start_, const uint8_t* p, uint32_t n) override { d.st_put(total, start_, p, n); }
	void one(float* l, float* r) override {
		step(d);
		for (int v = 0; v < 28; v++) { l[v] = d.st_vo[v][0]; r[v] = d.st_vo[v][1]; }
	}
};

// ---------------------------------------------------------------- NEC uPD7759 (Sega System 16/18/C2…)
// Header bit 31 = slave mode: the sound CPU feeds the ADPCM bytes. Like the player VGM files are
// made with, start is taken on the rising edge and slave data goes through a 64-byte FIFO.
struct ChipUPD : Native {
	upd7759_device d; bool slave; std::deque<uint8_t> fifo; int64_t budget = 0; int waits = 0;
	ChipUPD(uint32_t raw) : d(MC, "st", nullptr, raw & 0x3FFFFFFF), slave(raw >> 31) {
		voice = {"ADPCM"}; gain = 286.f / 32768.f;
		start(d); setmode(); setup((raw & 0x3FFFFFFF) / 4.0, 1);
	}
	void setmode() { d.m_mode = slave ? upd775x_device::MODE_SLAVE : upd775x_device::MODE_STAND_ALONE; }
	void reset() override { d.device_reset(); setmode(); fifo.clear(); }
	void write(int, int reg, int data) override {
		switch (reg) {
			case 0: d.internal_reset_w(data); setmode(); if (!d.m_reset) fifo.clear(); break;
			case 1: {
				const bool old = d.m_start; d.m_start = data != 0;
				if (d.m_state == upd775x_device::STATE_IDLE && !old && d.m_start && d.m_reset) { d.m_state = upd775x_device::STATE_START; d.m_clocks_left = 0; budget = 0; }
				break;
			}
			case 2: if (slave) { if (fifo.size() < 64) fifo.push_back(data); } else d.m_fifo_in = data; break;
			case 3: d.st_base = (uint32_t)data << 17; break;
		}
	}
	void block(int, uint32_t total, uint32_t start_, const uint8_t* p, uint32_t n) override { d.st_put(total, start_, p, n); }
	void one(float* l, float* r) override {
		if (!slave) { step(d); l[0] = r[0] = d.m_st->out[0] * 32768.f / 128.f; return; }
		if (d.m_state != upd775x_device::STATE_IDLE) {
			budget += 4;   // 4 chip clocks per output sample
			while (budget >= d.m_clocks_left) {
				budget -= d.m_clocks_left > 0 ? d.m_clocks_left : 0;
				if (d.m_state == upd775x_device::STATE_DROP_DRQ) {
					if (fifo.empty() && waits < 2) { waits++; d.m_clocks_left = 21; continue; }
					if (!fifo.empty()) { d.m_fifo_in = fifo.front(); fifo.pop_front(); }
					waits = 0;
				}
				d.advance_state();
				if (d.m_state == upd775x_device::STATE_IDLE) { budget = 0; break; }
				if (d.m_clocks_left <= 0) d.m_clocks_left = 1;
			}
		}
		l[0] = r[0] = d.m_state != upd775x_device::STATE_IDLE ? d.m_sample : 0;
	}
};

// ---------------------------------------------------------------- Ensoniq ES5503 DOC (Apple IIgs, Ensoniq Mirage/ESQ-1)
// Its output rate depends on how many oscillators are on; it runs here in steps of 1/88200 s and
// each output averages the chip's frames made in that time. Header 0xD4 = output channels.
struct ChipES03 : Native {
	es5503_device d; uint64_t clk64 = 0; double clk_acc = 0, per; int chans;
	float hl[32] = {}, hr[32] = {};
	ChipES03(uint32_t clk, int ch) : d(MC, "st", nullptr, clk) {
		chans = 1; while (chans < ch && chans < 16) chans <<= 1;
		d.set_channels(chans);
		voice = names("OSC", 32); gain = 2.04f / (float)((32768 * 8) << 8);
		start(d); per = clk / 88200.0; setup(88200, 32);
	}
	void reset() override { d.device_reset(); }
	void write(int, int reg, int data) override { d.run_to(clk64); d.write(reg, data); }
	void block(int, uint32_t total, uint32_t start_, const uint8_t* p, uint32_t n) override { d.st_put(total ? total : 0x20000, start_, p, n); }
	void one(float* l, float* r) override {
		clk_acc += per; const uint64_t k = (uint64_t)clk_acc; clk_acc -= k; clk64 += k;
		d.run_to(clk64);
		int frames = 0; float al[32] = {}, ar[32] = {};
		while (d.m_fifo_count) {
			const int32_t* f = &d.st_ofifo[d.m_fifo_head * 32];
			for (int o = 0; o < 32; o++) {
				const int c = d.st_ochan[o];
				if (chans == 1) { al[o] += f[o]; ar[o] += f[o]; }
				else if (c & 1) ar[o] += f[o]; else al[o] += f[o];
			}
			d.m_fifo_head = (d.m_fifo_head + 1) % es5503_device::FIFO_FRAMES; d.m_fifo_count--; frames++;
		}
		if (frames) for (int o = 0; o < 32; o++) { hl[o] = al[o] / frames; hr[o] = ar[o] / frames; }
		for (int o = 0; o < 32; o++) { l[o] = hl[o]; r[o] = hr[o]; }
	}
};

// ---------------------------------------------------------------- Yamaha YMF271 (OPX): 12 FM/PCM groups
struct ChipOPX : Native {
	ymf271_device d;
	ChipOPX(uint32_t clk) : d(MC, "st", nullptr, clk) {
		voice = names("FM", 12); gain = 2.0f / 32768.f;
		start(d); setup(clk / 384.0, 12);
	}
	void reset() override { d.device_reset(); }
	void write(int port, int reg, int data) override { d.write(port * 2, reg); d.write(port * 2 + 1, data); }
	void block(int, uint32_t total, uint32_t start_, const uint8_t* p, uint32_t n) override { d.st_put(total, start_, p, n); }
	void one(float* l, float* r) override {
		step(d);
		for (int v = 0; v < 12; v++) { l[v] = d.st_vo[v][0]; r[v] = d.st_vo[v][1]; }
	}
};

Chip* make_mame_chip(int type, uint32_t raw, const uint8_t* h, uint32_t hlen) {
	const uint32_t clk = raw & 0x3FFFFFFF;
	switch (type) {
		case 52: { const int dv = hlen > 0xD6 && h[0xD6] ? h[0xD6] * 4 : 288; return new ChipC352(clk, dv); }   // C352
		case 37: return new ChipK539(clk, hlen > 0x95 ? h[0x95] : 0);                                            // K054539
		case 31: return new ChipMPCM(clk);                                                                       // MultiPCM
		case 32: return new ChipUPD(raw);                                                                        // uPD7759
		case 48: return new ChipES03(clk, hlen > 0xD4 && h[0xD4] ? h[0xD4] : 1);                                 // ES5503
		case 22: return new ChipOPX(clk);                                                                        // YMF271
	}
	return nullptr;
}

}  // namespace rvgm
