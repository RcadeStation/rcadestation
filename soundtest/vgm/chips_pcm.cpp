// Sound Test VGM engine: sample (PCM/ADPCM) chips. Each adapter wraps an existing core
// (licence at each) or is written here, and reports every channel separately for the scopes.
#include <string.h>
#include <math.h>
#include <string>
#include <vector>
#include <memory>
#include <algorithm>
#include <array>
#include "vgm.h"

#include "rf5c68.h"            // MAME, BSD-3 (Furnace's copy)
#include "oki/okim6258.h"      // MAME, BSD-3 (Furnace's copy)
#include "ymz280b.h"           // MAME, BSD-3 (Furnace's copy)
#include "ga20/iremga20.h"     // MAME, BSD-3 (Furnace's copy)
// cam900's vgsound_emu (zlib). Its per-voice outputs are private members: open them up here.
#define private public
#define protected public
#include "msm6295/msm6295.hpp"
#include "k053260/k053260.hpp"
#undef private
#undef protected

namespace rvgm {

static std::vector<std::string> pnames(const char* p, int n) {
	std::vector<std::string> v; for (int i = 0; i < n; i++) v.push_back(p + std::to_string(i + 1)); return v;
}
struct Mem {
	std::vector<uint8_t> d;
	void put(uint32_t total, uint32_t start, const uint8_t* p, uint32_t n) {
		if (total && d.size() < total) d.resize(total, 0);
		if ((uint64_t)start + n > d.size()) d.resize(start + n, 0);
		memcpy(d.data() + start, p, n);
	}
	uint8_t at(uint32_t a) const { return a < d.size() ? d[a] : 0; }
};

// ---------------------------------------------------------------- RF5C68 / RF5C164 (Sega CD, FM Towns)
struct RF : rf5c68_device { RF(int bits) : rf5c68_device(bits) {} };
struct ChipRF : Native {
	RF dev; uint8_t mem[0x10000]; uint32_t clock;
	ChipRF(uint32_t clk, bool rf164) : dev(rf164 ? 16 : 10), clock(clk) {
		voice = pnames("PCM", 8); gain = 0.5f / 32768.f;
		reset();
	}
	void reset() override { memset(mem, 0, sizeof mem); dev.device_start(mem); dev.device_reset(); setup(clock / 384.0, 8); }
	void write(int port, int reg, int data) override { if (port) dev.rf5c68_mem_w(reg, data); else dev.rf5c68_w(reg, data); }
	void block(int, uint32_t, uint32_t start, const uint8_t* d, uint32_t n) override { for (uint32_t i = 0; i < n; i++) dev.rf5c68_mem_w(start + i, d[i]); }
	void ram(uint32_t addr, const uint8_t* d, uint32_t n) override { for (uint32_t i = 0; i < n; i++) dev.rf5c68_mem_w(addr + i, d[i]); }
	void one(float* l, float* r) override {
		s16 mixl, mixr, ch[16] = {0}; s16* outs[2] = {&mixl, &mixr}; s16* chs[16];
		for (int i = 0; i < 16; i++) chs[i] = &ch[i];
		dev.sound_stream_update(outs, chs, 1);
		for (int c = 0; c < 8; c++) { l[c] = ch[c * 2]; r[c] = ch[c * 2 + 1]; }
	}
};

// ---------------------------------------------------------------- PWM (32X), written for Sound Test
struct ChipPWM : Chip {
	int cycle = 0x400; float L = 0, R = 0; float pl = 0, pr = 0;
	ChipPWM() { voice = {"PWM-L", "PWM-R"}; }
	void reset() override { cycle = 0x400; L = R = 0; }
	void write(int, int reg, int v) override {
		auto lvl = [&](int x) { int c = cycle > 1 ? cycle : 0x400; return ((x & 0xFFF) - c / 2) / (float)(c / 2); };
		switch (reg) {
			case 1: cycle = ((v - 1) & 0xFFF); if (cycle < 2) cycle = 0x400; break;
			case 2: L = lvl(v); break;
			case 3: R = lvl(v); break;
			case 4: L = R = lvl(v); break;
		}
	}
	void render(int n, float* Lo, float* Ro, float** vo, uint64_t mute) override {
		const float g = 0.875f;
		for (int i = 0; i < n; i++) {
			// one-pole smoothing: the real output is filtered on the board
			pl += (L - pl) * 0.5f; pr += (R - pr) * 0.5f;
			if (vo) { vo[0][i] += pl * g; vo[1][i] += pr * g; }
			if (!(mute & 1)) Lo[i] += pl * g;
			if (!(mute & 2)) Ro[i] += pr * g;
		}
	}
};

// ---------------------------------------------------------------- OKIM6258 (Sharp X68000)
struct ChipOKI58 : Native {
	okim6258_device dev; uint32_t clock; int flags; int div = 0; int pan = 0;
	ChipOKI58(uint32_t clk, int f) : dev(clk), clock(clk), flags(f) { voice = {"ADPCM"}; gain = 1.0f / 2048.f * 0.21f; reset(); }
	void reset() override {
		dev.set_start_div(flags & 3); dev.set_type((flags >> 2 & 1) ? okim6258_device::TYPE_3BITS : okim6258_device::TYPE_4BITS);
		dev.set_outbits((flags >> 3 & 1) ? okim6258_device::OUTPUT_12BITS : okim6258_device::OUTPUT_10BITS);
		dev.device_start(); dev.device_reset();
		div = flags & 3; pan = 0;
		setup(dev.get_vclk(), 1);
	}
	void write(int, int reg, int d) override {
		switch (reg) {
			case 0x00: dev.ctrl_w(d); break;
			case 0x01: dev.data_w(d); break;
			case 0x02: pan = d; break;
			case 0x0C: dev.set_divider(d & 3); rate = dev.get_vclk(); break;
		}
	}
	void one(float* l, float* r) override {
		short s; dev.sound_stream_update(&s, 1);
		l[0] = (pan & 2) ? 0 : s; r[0] = (pan & 1) ? 0 : s;
	}
};

// ---------------------------------------------------------------- OKIM6295 (arcade: Capcom CPS1, Toaplan, Kaneko…)
struct Mem6295 : vgsound_emu::vgsound_emu_mem_intf {
	Mem rom; uint32_t bank = 0;
	u8 read_byte(u32 a) override { return rom.at(bank + (a & 0x3FFFF)); }
};
struct ChipOKI95 : Native {
	Mem6295 mem; msm6295_core dev{mem}; uint32_t clock; bool pin7; int k = 1;
	// the core takes one command byte at a time and latches it some cycles later; VGM files
	// write both bytes of a command at once, so they wait here for their turn
	uint8_t q[64]; int qh = 0, qn = 0;
	ChipOKI95(uint32_t raw) : clock(raw & 0x3FFFFFFF), pin7(raw >> 31) { voice = pnames("ADPCM", 4); gain = 1.0f / 2048.f * 4.1f; reset(); }
	void reset() override {
		dev.reset(); dev.ss_w(!pin7); mem.bank = 0; qh = qn = 0;
		rate();
	}
	// one step per output sample of the chip (clock/132, or /165 with pin 7 low): the engine then
	// interpolates between them. Stepping faster and holding each sample left a staircase (hiss above 4 kHz)
	void rate() { k = pin7 ? 132 : 165; setup((double)clock / k, 4); }
	void write(int, int reg, int d) override {
		if (reg == 0x00) { if (qn < 64) q[(qh + qn++) & 63] = d; }
		else if (reg == 0x0F) mem.bank = (uint32_t)d << 18;
		else if (reg == 0x0C) { bool p = d & 1; if (p != pin7) { pin7 = p; dev.ss_w(!pin7); rate(); } }
	}
	void block(int, uint32_t total, uint32_t start, const uint8_t* d, uint32_t n) override { mem.rom.put(total, start, d, n); }
	void one(float* l, float* r) override {
		int32_t a[4] = {0, 0, 0, 0};
		for (int i = 0; i < k; i++) {
			if (qn && !dev.m_command_pending) { dev.command_w(q[qh]); qh = (qh + 1) & 63; qn--; }
			dev.tick(); for (int v = 0; v < 4; v++) a[v] += dev.voice_out(v);
		}
		for (int v = 0; v < 4; v++) l[v] = r[v] = (float)a[v] / k;
	}
};

// ---------------------------------------------------------------- Konami SCC (K051649), written for Sound Test
struct ChipSCC : Native {
	uint32_t clock; int8_t wave[5][32]; uint16_t period[5]; uint8_t vol[5]; uint8_t keys = 0; double phase[5];
	ChipSCC(uint32_t clk) : clock(clk) { voice = pnames("SCC", 5); gain = 1.0f / 128.f / 15.f * 0.12f; reset(); }
	void reset() override { memset(wave, 0, sizeof wave); memset(period, 0, sizeof period); memset(vol, 0, sizeof vol); keys = 0; for (auto& p : phase) p = 0; setup(96000, 5); }
	void write(int port, int reg, int d) override {
		switch (port) {
			case 0: if (reg < 0x80) { wave[reg >> 5][reg & 31] = (int8_t)d; if (reg >= 0x60) wave[4][reg & 31] = (int8_t)d; } break;   // ch4 shares ch3's wave (K051649)
			case 1: { int c = (reg >> 1) % 5; period[c] = (reg & 1) ? ((period[c] & 0xFF) | (d & 15) << 8) : ((period[c] & 0xF00) | d); break; }
			case 2: vol[reg % 5] = d & 15; break;
			case 3: keys = d; break;
			case 4: if (reg < 0x20) wave[4][reg] = (int8_t)d; break;   // SCC+ 5th wave
		}
	}
	void one(float* l, float* r) override {
		for (int c = 0; c < 5; c++) {
			float v = 0;
			if ((keys >> c & 1) && period[c] > 8) {
				phase[c] += 2.0 * clock / (period[c] + 1) / rate;   // 32 steps per cycle: f = clock / (16 (period + 1))
				while (phase[c] >= 32) phase[c] -= 32;
				v = wave[c][(int)phase[c]] * vol[c];
			}
			l[c] = r[c] = v;
		}
	}
};

// ---------------------------------------------------------------- Konami K053260
struct Intf260 : k053260_intf { Mem rom; u8 read_sample(u32 a) override { return rom.at(a); } };
struct ChipK260 : Native {
	Intf260 intf; k053260_core dev{intf}; uint32_t clock;
	ChipK260(uint32_t clk) : clock(clk) { voice = pnames("PCM", 4); gain = 1.0f / 32768.f * 2.0f; reset(); }
	void reset() override { dev.reset(); setup(clock / 64.0, 4); }
	void write(int, int reg, int d) override { dev.write(reg, d); }
	void block(int, uint32_t total, uint32_t start, const uint8_t* d, uint32_t n) override { intf.rom.put(total, start, d, n); }
	void one(float* l, float* r) override {
		dev.tick(64);
		for (int v = 0; v < 4; v++) { l[v] = dev.m_voice[v].out(0); r[v] = dev.m_voice[v].out(1); }
		if (!dev.m_ctrl.sound_en()) for (int v = 0; v < 4; v++) l[v] = r[v] = 0;
	}
};

// ---------------------------------------------------------------- YMZ280B (Data East, Cave…)
struct ChipYMZ : Native {
	ymz280b_device dev; std::vector<uint8_t> mem; uint32_t clock;
	ChipYMZ(uint32_t clk) : mem(0x1000002, 0), clock(clk) { voice = pnames("PCM", 8); gain = 1.19f / 32768.f; reset(); }
	void reset() override { dev.device_start(mem.data()); dev.device_reset(); setup(clock / 384.0, 8); }
	void write(int, int reg, int d) override { dev.write(0, reg); dev.write(1, d); }
	void block(int, uint32_t, uint32_t start, const uint8_t* d, uint32_t n) override {
		if (start >= 0x1000000) return; if (start + n > 0x1000000) n = 0x1000000 - start;
		memcpy(mem.data() + start, d, n);
	}
	void one(float* l, float* r) override {
		s16 o[16]; s16* p[16]; for (int i = 0; i < 16; i++) p[i] = &o[i];
		dev.sound_stream_update(p, 1);
		for (int v = 0; v < 8; v++) { l[v] = o[v * 2]; r[v] = o[v * 2 + 1]; }
	}
};

// ---------------------------------------------------------------- Irem GA20
struct IntfGA20 : iremga20_intf { Mem rom; u8 read_byte(u32 a) override { return rom.at(a); } };
struct ChipGA20 : Native {
	IntfGA20 intf; iremga20_device dev{intf}; uint32_t clock;
	ChipGA20(uint32_t clk) : clock(clk) { voice = pnames("PCM", 4); gain = 1.0f / 32768.f * 0.31f; reset(); }
	void reset() override { dev.device_reset(); setup(clock / 4.0, 4); }
	void write(int, int reg, int d) override { dev.write(reg, d); }
	void block(int, uint32_t total, uint32_t start, const uint8_t* d, uint32_t n) override { intf.rom.put(total, start, d, n); }
	void one(float* l, float* r) override { short o[4]; dev.sound_stream_update(o, 1); for (int v = 0; v < 4; v++) l[v] = r[v] = o[v]; }
};

Chip* make_pcm_chip(int type, uint32_t raw, const uint8_t* h, uint32_t hlen) {
	const uint32_t clock = raw & 0x3FFFFFFF;
	switch (type) {
		case 13: return new ChipRF(clock, false);                              // RF5C68
		case 24: return new ChipRF(clock, true);                               // RF5C164
		case 25: return new ChipPWM();                                         // PWM
		case 33: return new ChipOKI58(clock, hlen > 0x94 ? h[0x94] : 0);       // OKIM6258
		case 35: return new ChipOKI95(raw);                                    // OKIM6295
		case 36: return new ChipSCC(clock);                                    // K051649
		case 40: return new ChipK260(clock);                                   // K053260
		case 23: return new ChipYMZ(clock);                                    // YMZ280B
		case 53: return new ChipGA20(clock);                                   // GA20
	}
	return make_blip_chip(type, raw, h, hlen);
}

}  // namespace rvgm
