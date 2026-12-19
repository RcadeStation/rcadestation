// Sound Test VGM engine: the chips. Each adapter wraps an existing emulator (licence noted
// at each) and reports every channel separately for the scopes.
#include "vgm.h"
#include <string.h>
#include <vector>

#include <math.h>
#include "ymfm_opm.h"
#include "ymfm_opn.h"
#include "ymfm_opl.h"
#include "ymfm_misc.h"
#include "ymfm_fm.ipp"   // engine templates, instantiated for the per-channel calls below
#include "segapcm.h"

namespace rvgm {

static inline uint32_t rd32(const uint8_t* p) { return p[0] | (p[1] << 8) | (p[2] << 16) | ((uint32_t)p[3] << 24); }

// ROM images that chips read samples from (VGM data blocks 0x80-0xBF)
struct Rom {
	std::vector<uint8_t> d;
	void put(uint32_t total, uint32_t start, const uint8_t* p, uint32_t n) {
		if (total && d.size() < total) d.resize(total, 0);
		if ((uint64_t)start + n > d.size()) d.resize(start + n, 0);
		memcpy(d.data() + start, p, n);
	}
	uint8_t at(uint32_t a) const { return a < d.size() ? d[a] : 0; }
};

// ---------------------------------------------------------------- ymfm base (BSD-3, Aaron Giles)
struct YmIntf : ymfm::ymfm_interface {
	Rom rom[4];   // by ymfm access class
	uint8_t ymfm_external_read(ymfm::access_class type, uint32_t address) override { return rom[type & 3].at(address); }
};

// ---------------------------------------------------------------- YM2151 (OPM)
struct OPM : ymfm::ym2151 {
	using ymfm::ym2151::ym2151;
	// one sample, each of the 8 channels on its own (the chip's 10.3 DAC applied per channel)
	void split(int32_t out[8][2]) {
		m_fm.clock(fm_engine::ALL_CHANNELS);
		for (int c = 0; c < 8; c++) {
			output_data o; o.clear();
			m_fm.output(o, 0, 32767, 1u << c);
			o.roundtrip_fp();
			out[c][0] = o.data[0]; out[c][1] = o.data[1];
		}
	}
};

struct ChipOPM : Native {
	YmIntf intf; OPM chip{intf}; uint32_t clock;
	ChipOPM(uint32_t clk) : clock(clk) {
		for (int i = 1; i <= 8; i++) voice.push_back("FM" + std::to_string(i));
		gain = 2.0f / 32768.f;   // libvgm's balance against SegaPCM / uPD7759 / OKI (was half as loud)
		reset();
	}
	// ymfm looks at the key-on register once per sample, so a key off and key on written in the
	// same sample (common in VGM logs: the driver's few microseconds between them are lost) would
	// merge and the note never restarts: Shinobi's drums then ring on as static. The real chip,
	// Nuked OPM and MAME restart it, so a key on that follows a key off of the same channel
	// within one sample waits for the next one (16 µs).
	uint8_t off_since_clock = 0;           // channels keyed off since the last sample
	std::vector<std::pair<uint8_t, uint8_t>> held;   // writes waiting for the next sample
	void reset() override { chip.reset(); off_since_clock = 0; held.clear(); setup(chip.sample_rate(clock), 8); }
	void put(int reg, int data) { chip.write_address(reg); chip.write_data(data); }
	void write(int, int reg, int data) override {
		if (reg == 0x08) {
			const int ch = data & 7;
			if (!held.empty() || (off_since_clock >> ch & 1 && data & 0x78)) { held.push_back({(uint8_t)reg, (uint8_t)data}); return; }
			if (!(data & 0x78)) off_since_clock |= 1 << ch;
		} else if (!held.empty()) { held.push_back({(uint8_t)reg, (uint8_t)data}); return; }   // keep the order
		put(reg, data);
	}
	void one(float* l, float* r) override {
		int32_t o[8][2]; chip.split(o);
		for (int c = 0; c < 8; c++) { l[c] = o[c][0]; r[c] = o[c][1]; }
		off_since_clock = 0;
		if (!held.empty()) { auto h = std::move(held); held.clear(); for (auto& w : h) write(0, w.first, w.second); }
	}
};

// ---------------------------------------------------------------- SegaPCM (MAME, BSD-3; Furnace's per-channel copy)
struct ChipSegaPCM : Native {
	segapcm_device dev; Rom rom; uint32_t clock, intf;
	ChipSegaPCM(uint32_t clk, uint32_t interface_reg) : clock(clk), intf(interface_reg) {
		for (int i = 1; i <= 16; i++) voice.push_back("PCM" + std::to_string(i));
		gain = 1.0f / 32768.f * 1.5f;
		dev.set_read([this](unsigned int a) -> unsigned char { return rom.at(a); });
		reset();
	}
	void reset() override {
		dev.set_bank(intf ? intf : segapcm_device::BANK_512);
		dev.device_start();
		setup(clock / 128.0, 16);
	}
	void write(int, int reg, int data) override { dev.write(reg, data); }
	void block(int type, uint32_t total, uint32_t start, const uint8_t* d, uint32_t n) override { rom.put(total, start, d, n); }
	void one(float* l, float* r) override {
		int out[2]; dev.sound_stream_update(out);
		for (int c = 0; c < 16; c++) { l[c] = dev.lastOut[c][0]; r[c] = dev.lastOut[c][1]; }
	}
};

// ---------------------------------------------------------------- shared helpers
static std::vector<std::string> names(const char* p, int n, int from = 1) {
	std::vector<std::string> v; for (int i = 0; i < n; i++) v.push_back(p + std::to_string(i + from)); return v;
}
// each FM channel of a ymfm engine on its own
template<class E> static void fm_split(E& fm, const int* chans, int n, int rshift, int clip, float* l, float* r, float post = 1.f) {
	for (int k = 0; k < n; k++) {
		typename E::output_data o; o.clear();
		fm.output(o, rshift, clip, 1u << chans[k]);
		l[k] = o.data[0] * post; r[k] = (E::OUTPUTS > 1 ? o.data[1] : o.data[0]) * post;
	}
}
static const int CH_SEQ[18] = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17};

// A chip made of parts that run at different rates (FM + SSG on the OPN family)
struct Part : Native { void write(int, int, int) override {} };
struct Multi : Chip {
	std::vector<Part*> parts;
	~Multi() { for (auto p : parts) delete p; }
	void finish() { voice.clear(); for (auto p : parts) for (auto& v : p->voice) voice.push_back(v); }
	void render(int n, float* L, float* R, float** vo, uint64_t mute) override {
		int v0 = 0;
		for (auto p : parts) { p->render(n, L, R, vo ? vo + v0 : nullptr, mute >> v0); v0 += (int)p->voice.size(); }
	}
};

// SSG (AY-3-8910 family) via ymfm's engine: 3 square channels. Runs at clock/8, averaged
// down by k so the rate stays near 2x44.1 kHz.
struct SSGPart : Part {
	ymfm::ssg_engine* ssg; int k = 1;
	void configure(ymfm::ssg_engine* e, double tick_rate, const char* prefix) {
		ssg = e; voice = names(prefix, 3);
		k = (int)(tick_rate / 88200); if (k < 1) k = 1;
		gain = 1.0f / 32768.f * 0.6f;
		setup(tick_rate / k, 3);
	}
	void one(float* l, float* r) override {
		int32_t a[3] = {0, 0, 0};
		for (int i = 0; i < k; i++) {
			ssg->clock();
			ymfm::ssg_engine::output_data o; o.clear(); ssg->output(o);
			a[0] += o.data[0]; a[1] += o.data[1]; a[2] += o.data[2];
		}
		for (int c = 0; c < 3; c++) l[c] = r[c] = (float)a[c] / k;
	}
};

// ---------------------------------------------------------------- YM2203 (OPN): 3 FM + SSG
struct X2203 : ymfm::ym2203 { using ym2203::ym2203; fm_engine& fm() { return m_fm; } ymfm::ssg_engine& ssg() { return m_ssg; } };
struct ChipOPN : Multi {
	YmIntf intf; X2203 chip{intf}; uint32_t clock;
	struct FM : Part { X2203* c; void one(float* l, float* r) override { c->fm().clock(0xff); fm_split(c->fm(), CH_SEQ, 3, 0, 32767, l, r); } } fmp;
	SSGPart ssgp;
	ChipOPN(uint32_t clk) : clock(clk) {
		fmp.c = &chip; fmp.voice = names("FM", 3); fmp.gain = 1.6f / 32768.f;
		parts = {&fmp, &ssgp}; reset(); finish();
	}
	~ChipOPN() { parts.clear(); }
	void reset() override {
		chip.reset(); chip.set_fidelity(ymfm::OPN_FIDELITY_MIN);
		fmp.setup(chip.fm().sample_rate(clock), 3);
		ssgp.configure(&chip.ssg(), chip.ssg_effective_clock(clock) / 8.0, "SSG");
	}
	void write(int, int reg, int data) override { chip.write(0, reg); chip.write(1, data); }
};

// ---------------------------------------------------------------- YM2608 (OPNA): 6 FM + SSG + rhythm + ADPCM
struct X2608 : ymfm::ym2608 { using ym2608::ym2608; fm_engine& fm() { return m_fm; } ymfm::ssg_engine& ssg() { return m_ssg; }
	ymfm::adpcm_a_engine& aa() { return m_adpcm_a; } ymfm::adpcm_b_engine& ab() { return m_adpcm_b; } uint8_t irq() { return m_irq_enable; } };
struct ChipOPNA : Multi {
	YmIntf intf; X2608 chip{intf}; uint32_t clock;
	struct FM : Part { X2608* c;
		void one(float* l, float* r) override {
			uint32_t env = c->fm().clock(0xff);
			if ((env & 3) == 0) c->aa().clock((env >> 2 & 1) ? 0x0f : 0x3f);
			c->ab().clock();
			const int nfm = (c->irq() & 0x80) ? 6 : 3;
			fm_split(c->fm(), CH_SEQ, nfm, 1, 32767, l, r);
			for (int k = nfm; k < 6; k++) l[k] = r[k] = 0;
			for (int a = 0; a < 6; a++) { ymfm::ymfm_output<2> o; o.clear(); c->aa().output(o, 1u << a); l[6 + a] = o.data[0]; r[6 + a] = o.data[1]; }
			ymfm::ymfm_output<2> o; o.clear(); c->ab().output(o, 1); l[12] = o.data[0]; r[12] = o.data[1];
		} } fmp;
	SSGPart ssgp;
	ChipOPNA(uint32_t clk) : clock(clk) {
		fmp.c = &chip; fmp.voice = names("FM", 6);
		for (auto n : {"KICK", "SNARE", "CYMBAL", "HIHAT", "TOM", "RIM"}) fmp.voice.push_back(n);
		fmp.voice.push_back("ADPCM");
		fmp.gain = 1.4f / 32768.f;
		parts = {&fmp, &ssgp}; reset(); finish();
	}
	~ChipOPNA() { parts.clear(); }
	void reset() override {
		chip.reset(); chip.set_fidelity(ymfm::OPN_FIDELITY_MIN);
		fmp.setup(chip.fm().sample_rate(clock), 13);
		ssgp.configure(&chip.ssg(), chip.ssg_effective_clock(clock) / 8.0, "SSG");
	}
	void write(int port, int reg, int data) override { chip.write(port * 2, reg); chip.write(port * 2 + 1, data); }
	void block(int type, uint32_t total, uint32_t start, const uint8_t* d, uint32_t n) override { intf.rom[ymfm::ACCESS_ADPCM_B].put(total, start, d, n); }
};

// ---------------------------------------------------------------- YM2610/B (OPNB, Neo Geo): FM + SSG + 6 ADPCM-A + ADPCM-B
template<class B> struct X2610T : B { using B::B; typename B::fm_engine& fm() { return this->m_fm; } ymfm::ssg_engine& ssg() { return this->m_ssg; }
	ymfm::adpcm_a_engine& aa() { return this->m_adpcm_a; } ymfm::adpcm_b_engine& ab() { return this->m_adpcm_b; } uint32_t fmmask() { return this->m_fm_mask; } };
template<class B> struct ChipOPNBT : Multi {
	YmIntf intf; X2610T<B> chip{intf}; uint32_t clock; int fch[6]; int nfm = 0;
	struct FM : Part { ChipOPNBT* o;
		void one(float* l, float* r) override {
			auto& c = o->chip;
			uint32_t env = c.fm().clock(c.fmmask());
			if ((env & 3) == 0) c.aa().clock(0x3f);
			c.ab().clock();
			fm_split(c.fm(), o->fch, o->nfm, 1, 32767, l, r);
			for (int a = 0; a < 6; a++) { ymfm::ymfm_output<2> q; q.clear(); c.aa().output(q, 1u << a); l[o->nfm + a] = q.data[0]; r[o->nfm + a] = q.data[1]; }
			ymfm::ymfm_output<2> q; q.clear(); c.ab().output(q, 1); l[o->nfm + 6] = q.data[0]; r[o->nfm + 6] = q.data[1];
		} } fmp;
	SSGPart ssgp;
	ChipOPNBT(uint32_t clk) : clock(clk) {
		const uint32_t m = chip.fmmask();
		for (int c = 0; c < 6; c++) if (m >> c & 1) fch[nfm++] = c;
		fmp.o = this; fmp.voice = names("FM", nfm);
		for (auto& v : names("PCM", 6)) fmp.voice.push_back(v);
		fmp.voice.push_back("ADPCM");
		fmp.gain = 1.6f / 32768.f;
		parts = {&fmp, &ssgp}; reset(); finish();
	}
	~ChipOPNBT() { parts.clear(); }
	void reset() override {
		chip.reset();
		fmp.setup(chip.fm().sample_rate(clock), nfm + 7);
		ssgp.configure(&chip.ssg(), chip.ssg_effective_clock(clock) / 8.0, "SSG");
	}
	void write(int port, int reg, int data) override { chip.write(port * 2, reg); chip.write(port * 2 + 1, data); }
	void block(int type, uint32_t total, uint32_t start, const uint8_t* d, uint32_t n) override {
		intf.rom[type == 0x82 ? ymfm::ACCESS_ADPCM_A : ymfm::ACCESS_ADPCM_B].put(total, start, d, n);
	}
};

// ---------------------------------------------------------------- YM2612 (OPN2) when mixed with chips libgme lacks
struct X2612 : ymfm::ym2612 { using ym2612::ym2612; fm_engine& fm() { return m_fm; } bool dac_on() { return m_dac_enable; } int dac() { return m_dac_data; } };
struct ChipOPN2 : Native {
	YmIntf intf; X2612 chip{intf}; uint32_t clock;
	ChipOPN2(uint32_t clk) : clock(clk) { voice = names("FM", 6); gain = 1.6f / 32768.f; reset(); }
	void reset() override { chip.reset(); setup(chip.sample_rate(clock), 6); }
	void write(int port, int reg, int data) override { chip.write(port * 2, reg); chip.write(port * 2 + 1, data); }
	void one(float* l, float* r) override {
		chip.fm().clock(0xff);
		const bool dac = chip.dac_on();
		// the chip's 9-bit DAC: each channel's output, scaled as ymfm's ym2612 mix does
		const float k = 128.f * 64.f / (6 * 65);
		fm_split(chip.fm(), CH_SEQ, dac ? 5 : 6, 5, 256, l, r, k);
		if (dac) {
			const float v = (int16_t(chip.dac() << 7) >> 7) * k;
			l[5] = chip.fm().regs().ch_output_0(0x102) ? v : 0;
			r[5] = chip.fm().regs().ch_output_1(0x102) ? v : 0;
		}
	}
};

// ---------------------------------------------------------------- OPL family: YM3526, YM3812, Y8950, YMF262; OPLL YM2413
template<class B, int NCH, int RSHIFT> struct XOPL : B { using B::B; typename B::fm_engine& fm() { return this->m_fm; } };
template<class B, int NCH, int RSHIFT> struct ChipOPLT : Native {
	YmIntf intf; XOPL<B, NCH, RSHIFT> chip{intf}; uint32_t clock;
	ChipOPLT(uint32_t clk) : clock(clk) { voice = names("FM", NCH); gain = (RSHIFT ? 1.0f : 0.5f) / 32768.f; reset(); }
	void reset() override { chip.reset(); setup(chip.sample_rate(clock), NCH); }
	void write(int port, int reg, int data) override { chip.write(port * 2, reg); chip.write(port * 2 + 1, data); }
	void one(float* l, float* r) override { chip.fm().clock(0xffffffff); fm_split(chip.fm(), CH_SEQ, NCH, RSHIFT, 32767, l, r); }
};
// ---------------------------------------------------------------- YMF278B (OPL4, MoonSound): 24 PCM + 18 FM
// ROM (block 0x84) at 0, sample RAM (block 0x87, and writes through the chip) from 0x200000.
// The built-in wavetable ROM (YRW801) is Yamaha's and isn't shipped: tunes that use it play
// their FM and RAM samples only.
struct X278 : ymfm::ymf278b { using ymf278b::ymf278b; fm_engine& fm() { return m_fm; } ymfm::pcm_engine& pcm() { return m_pcm; } uint32_t& fmpos() { return m_fm_pos; } };
struct Opl4Intf : YmIntf {
	void ymfm_external_write(ymfm::access_class type, uint32_t a, uint8_t d) override {
		if (type != ymfm::ACCESS_PCM || a < 0x200000) return;
		Rom& m = rom[ymfm::ACCESS_PCM & 3]; if (a >= m.d.size()) m.d.resize(a + 1, 0); m.d[a] = d;
	}
};
struct ChipOPL4 : Native {
	Opl4Intf intf; X278 chip{intf}; uint32_t clock;
	ChipOPL4(uint32_t clk) : clock(clk) { voice = names("PCM", 24); for (auto& n : names("FM", 18)) voice.push_back(n); gain = 0.74f / 32768.f; reset(); }
	void reset() override { chip.reset(); setup(chip.sample_rate(clock), 42); }
	void write(int port, int reg, int data) override { chip.write(port * 2, reg); chip.write(port * 2 + 1, data); }
	void block(int type, uint32_t total, uint32_t start, const uint8_t* d, uint32_t n) override {
		Rom& m = intf.rom[ymfm::ACCESS_PCM & 3];
		if (type == 0x84) m.put(0, start, d, n);
		else m.put(0, 0x200000 + start, d, n);
	}
	void one(float* l, float* r) override {
		static const int16_t mix[8] = { 0x7fa, 0x5a4, 0x3fd, 0x2d2, 0x1fe, 0x169, 0xff, 0 };
		auto& pr = chip.pcm().regs();
		const int pl = mix[pr.mix_pcm_l()], prr = mix[pr.mix_pcm_r()], fl = mix[pr.mix_fm_l()], fr = mix[pr.mix_fm_r()];
		uint32_t& fp = chip.fmpos();
		fp += 21; if (fp >= 171) { chip.fm().clock(0x3ffff); fp -= 171; }
		chip.fm().clock(0x3ffff);
		chip.pcm().clock(0xffffff);
		for (int c = 0; c < 24; c++) {
			ymfm::pcm_engine::output_data o; o.clear(); chip.pcm().output(o, 1u << c);
			l[c] = (o.data[0] * pl >> 11) + o.data[2]; r[c] = (o.data[1] * prr >> 11) + o.data[3];
		}
		for (int c = 0; c < 18; c++) {
			X278::fm_engine::output_data o; o.clear(); chip.fm().output(o, 0, 32767, 1u << c);
			l[24 + c] = (o.data[0] * fl >> 11) + o.data[2]; r[24 + c] = (o.data[1] * fr >> 11) + o.data[3];
		}
	}
};
struct X8950 : ymfm::y8950 { using y8950::y8950; fm_engine& fm() { return m_fm; } ymfm::adpcm_b_engine& ab() { return m_adpcm_b; } };
struct ChipY8950 : Native {
	YmIntf intf; X8950 chip{intf}; uint32_t clock;
	ChipY8950(uint32_t clk) : clock(clk) { voice = names("FM", 9); voice.push_back("ADPCM"); gain = 1.0f / 32768.f; reset(); }
	void reset() override { chip.reset(); setup(chip.sample_rate(clock), 10); }
	void write(int, int reg, int data) override { chip.write(0, reg); chip.write(1, data); }
	void block(int, uint32_t total, uint32_t start, const uint8_t* d, uint32_t n) override { intf.rom[ymfm::ACCESS_ADPCM_B].put(total, start, d, n); }
	void one(float* l, float* r) override {
		chip.fm().clock(0xffffffff); chip.ab().clock();
		fm_split(chip.fm(), CH_SEQ, 9, 1, 32767, l, r);
		ymfm::ymfm_output<1> o; o.clear(); chip.ab().output(o, 3); l[9] = r[9] = o.data[0];
	}
};
struct X2413 : ymfm::ym2413 { using ym2413::ym2413; fm_engine& fm() { return m_fm; } };
struct ChipOPLL : Native {
	YmIntf intf; X2413 chip{intf}; uint32_t clock;
	ChipOPLL(uint32_t clk) : clock(clk) { voice = names("FM", 9); gain = 4.5f / 32768.f; reset(); }
	void reset() override { chip.reset(); setup(chip.sample_rate(clock), 9); }
	void write(int, int reg, int data) override { chip.write(0, reg); chip.write(1, data); }
	// the YM2413 is a mono chip: its two outputs are melody and rhythm (drums), not left/right
	void one(float* l, float* r) override {
		chip.fm().clock(0xffffffff); fm_split(chip.fm(), CH_SEQ, 9, 5, 256, l, r, 128.f / 9);
		for (int k = 0; k < 9; k++) l[k] = r[k] = l[k] + r[k];
	}
};

// ---------------------------------------------------------------- AY-3-8910 / YM2149 (standalone)
struct ChipAY : Multi {
	YmIntf intf; ymfm::ym2149 chip{intf}; uint32_t clock;
	struct Exp : ymfm::ym2149 { ymfm::ssg_engine& ssg() { return m_ssg; } };
	SSGPart p;
	ChipAY(uint32_t clk, int flags) : clock(clk) {
		if (flags & 0x10) clock /= 2;   // YM2149 with its clock divider pin set
		parts = {&p}; reset(); finish();
	}
	~ChipAY() { parts.clear(); }
	void reset() override { chip.reset(); p.configure(&static_cast<Exp&>(chip).ssg(), clock / 8.0, "PSG"); }
	void write(int, int reg, int data) override { chip.write_address(reg); chip.write_data(data); }
};

// ---------------------------------------------------------------- SN76489 / SN76496 (written for Sound Test)
struct ChipSN : Native {
	uint32_t clock; int k = 1;
	int fb = 0x0009, width = 16; bool ti_noise = false;
	uint16_t period[4]; uint8_t vol[4]; int cnt[4]; int out[4]; uint32_t lfsr; int latch = 0; uint8_t stereo = 0xFF;
	float amp[16];
	ChipSN(uint32_t clk, const uint8_t* h, uint32_t hlen) : clock(clk & 0x3FFFFFFF) {
		if (hlen > 0x2A && h[0x28]) { fb = h[0x28] | h[0x29] << 8; width = h[0x2A] ? h[0x2A] : 16; }
		voice = {"SQ1", "SQ2", "SQ3", "NOISE"};
		for (int i = 0; i < 15; i++) amp[i] = powf(10.f, -0.1f * i); amp[15] = 0;
		gain = 0.25f;
		reset();
	}
	void reset() override {
		for (int i = 0; i < 4; i++) { period[i] = 0; vol[i] = 15; cnt[i] = 0; out[i] = 1; }
		lfsr = 1u << (width - 1); latch = 0; stereo = 0xFF;
		const double tick = clock / 16.0;
		k = (int)(tick / 88200); if (k < 1) k = 1;
		setup(tick / k, 4);
	}
	void write(int port, int, int d) override {
		if (port == 1) { stereo = d; return; }   // Game Gear stereo
		if (d & 0x80) {
			latch = d >> 5 & 3;
			if (d & 0x10) vol[latch] = d & 15;
			else if (latch == 3) { period[3] = d & 7; lfsr = 1u << (width - 1); }
			else period[latch] = (period[latch] & 0x3F0) | (d & 15);
		} else {
			if (latch == 3) { period[3] = d & 7; lfsr = 1u << (width - 1); }
			else period[latch] = (period[latch] & 15) | (d & 0x3F) << 4;
		}
	}
	static int parity(uint32_t x) { x ^= x >> 16; x ^= x >> 8; x ^= x >> 4; x ^= x >> 2; x ^= x >> 1; return x & 1; }
	void one(float* l, float* r) override {
		float acc[4] = {0, 0, 0, 0};
		for (int i = 0; i < k; i++) {
			for (int c = 0; c < 3; c++) {
				if (--cnt[c] <= 0) { cnt[c] = period[c] ? period[c] : 1; if (period[c] > 1) out[c] ^= 1; else out[c] = 1; }
				acc[c] += out[c] ? amp[vol[c]] : -amp[vol[c]];
			}
			if (--cnt[3] <= 0) {
				const int np = period[3] & 3;
				cnt[3] = np == 3 ? (period[2] ? period[2] : 1) : (0x10 << np);
				out[3] ^= 1;
				if (out[3]) {
					const int bit = (period[3] & 4) ? parity(lfsr & fb) : (lfsr & 1);
					lfsr = (lfsr >> 1) | (bit << (width - 1));
				}
			}
			acc[3] += (lfsr & 1) ? amp[vol[3]] : -amp[vol[3]];
		}
		for (int c = 0; c < 4; c++) {
			const float v = acc[c] / k;
			l[c] = (stereo >> (c + 4) & 1) ? v : 0; r[c] = (stereo >> c & 1) ? v : 0;
		}
	}
};

// ---------------------------------------------------------------- factory
Chip* make_chip(int type, uint32_t raw, const uint8_t* h, uint32_t hlen) {
	const uint32_t clock = raw & 0x3FFFFFFF;
	switch (type) {
		case 0:  return new ChipSN(raw, h, hlen);                               // SN76489
		case 1:  return new ChipOPLL(clock);                                    // YM2413
		case 8:  return new ChipOPN2(clock);                                    // YM2612
		case 14: return new ChipOPN(clock);                                     // YM2203
		case 15: return new ChipOPNA(clock);                                    // YM2608
		case 16: if (raw & 0x80000000) return new ChipOPNBT<ymfm::ym2610b>(clock); return new ChipOPNBT<ymfm::ym2610>(clock);
		case 17: return new ChipOPLT<ymfm::ym3812, 9, 1>(clock);                // YM3812
		case 18: return new ChipOPLT<ymfm::ym3526, 9, 1>(clock);                // YM3526
		case 19: return new ChipY8950(clock);                                   // Y8950
		case 20: return new ChipOPLT<ymfm::ymf262, 18, 0>(clock);               // YMF262
		case 21: return new ChipOPL4(clock);                                    // YMF278B (OPL4)
		case 26: return new ChipAY(clock, hlen > 0x79 ? h[0x79] : 0);           // AY8910
		default: return make_pcm_chip(type, raw, h, hlen);
		case 9:  return new ChipOPM(clock);                                     // YM2151
		case 11: return new ChipSegaPCM(clock, hlen >= 0x40 ? rd32(h + 0x3C) : 0);   // SegaPCM
	}
	return nullptr;
}

}  // namespace rvgm
