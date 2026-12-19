// Sound Test VGM engine: file reader, command interpreter, DAC streams, mixing.
// Format: https://vgmrips.net/wiki/VGM_Specification (written from the specification).
#include "vgm.h"
#include <string.h>
#include <math.h>

namespace rvgm {

static inline uint32_t rd32(const uint8_t* p) { return p[0] | (p[1] << 8) | (p[2] << 16) | ((uint32_t)p[3] << 24); }
static inline uint16_t rd16(const uint8_t* p) { return p[0] | (p[1] << 8); }

// ---------------------------------------------------------------- Native (rate conversion)
void Native::setup(double native_rate, int voices) {
	rate = native_rate > 0 ? native_rate : VGM_RATE;
	pl.assign(voices, 0); pr.assign(voices, 0); nl.assign(voices, 0); nr.assign(voices, 0);
	pos = 1.0;
}

void Native::render(int n, float* L, float* R, float** vo, uint64_t mute) {
	const int V = (int)pl.size();
	const double step = rate / VGM_RATE;
	for (int i = 0; i < n; i++) {
		while (pos >= 1.0) {
			pl.swap(nl); pr.swap(nr);
			for (int v = 0; v < V; v++) { nl[v] = 0; nr[v] = 0; }
			one(nl.data(), nr.data());
			pos -= 1.0;
		}
		const float t = (float)pos, u = 1.0f - t;
		float sl = 0, sr = 0;
		for (int v = 0; v < V; v++) {
			const float l = (pl[v] * u + nl[v] * t) * gain, r = (pr[v] * u + nr[v] * t) * gain;
			if (vo) vo[v][i] += (l + r) * 0.5f;
			if (!(mute >> v & 1)) { sl += l; sr += r; }
		}
		L[i] += sl; R[i] += sr;
		pos += step;
	}
}

// ---------------------------------------------------------------- header chips
// header clock offset -> chip type id ((offset - 0x0C) / 4)
static const struct { int off; const char* name; } HEADER_CHIPS[] = {
	{0x0C, "SN76489"}, {0x10, "YM2413"}, {0x2C, "YM2612"}, {0x30, "YM2151"}, {0x38, "SegaPCM"}, {0x40, "RF5C68"},
	{0x44, "YM2203"}, {0x48, "YM2608"}, {0x4C, "YM2610"}, {0x50, "YM3812"}, {0x54, "YM3526"}, {0x58, "Y8950"},
	{0x5C, "YMF262"}, {0x60, "YMF278B"}, {0x64, "YMF271"}, {0x68, "YMZ280B"}, {0x6C, "RF5C164"}, {0x70, "PWM"},
	{0x74, "AY8910"}, {0x80, "GB DMG"}, {0x84, "NES APU"}, {0x88, "MultiPCM"}, {0x8C, "uPD7759"}, {0x90, "OKIM6258"},
	{0x98, "OKIM6295"}, {0x9C, "K051649"}, {0xA0, "K054539"}, {0xA4, "HuC6280"}, {0xA8, "C140"}, {0xAC, "K053260"},
	{0xB0, "Pokey"}, {0xB4, "QSound"}, {0xB8, "SCSP"}, {0xC0, "WonderSwan"}, {0xC4, "VSU"}, {0xC8, "SAA1099"},
	{0xCC, "ES5503"}, {0xD0, "ES5506"}, {0xD8, "X1-010"}, {0xDC, "C352"}, {0xE0, "GA20"},
};
static inline int type_of(int off) { return (off - 0x0C) / 4; }
enum { T_SN = 0, T_OPLL = 1, T_OPN2 = 8, T_OPM = 9, T_SPCM = 11, T_RF68 = 13, T_OPN = 14, T_OPNA = 15, T_OPNB = 16,
	T_OPL2 = 17, T_OPL = 18, T_Y8950 = 19, T_OPL3 = 20, T_OPL4 = 21, T_OPX = 22, T_YMZ = 23, T_RF164 = 24, T_PWM = 25,
	T_AY = 26, T_GB = 29, T_NES = 30, T_MPCM = 31, T_UPD = 32, T_OKI58 = 33, T_OKI95 = 35, T_SCC = 36, T_K539 = 37,
	T_HUC = 38, T_C140 = 39, T_K260 = 40, T_POKEY = 41, T_QS = 42, T_SCSP = 43, T_WS = 45, T_VSU = 46, T_SAA = 47,
	T_ES03 = 48, T_ES06 = 49, T_X1 = 51, T_C352 = 52, T_GA20 = 53 };

Player::~Player() { for (auto c : chips) delete c; }

void Player::add(int type, int second, Chip* c) {
	by_type.push_back({type * 2 + second, c});
	chip_voice0.push_back((int)voice_names.size());
	for (auto& v : c->voice) voice_names.push_back(second ? v + "'" : v);
	chips.push_back(c);
}

Chip* Player::chip_for(int type, int second) {
	for (auto& p : by_type) if (p.first == type * 2 + second) return p.second;
	return nullptr;
}

bool Player::open(const uint8_t* d, size_t n, std::string& err) {
	if (n < 0x40 || memcmp(d, "Vgm ", 4)) { err = "Not a VGM file"; return false; }
	data.assign(d, d + n);
	const uint8_t* h = data.data();
	version = rd32(h + 8);
	total = rd32(h + 0x18);
	loop_off = rd32(h + 0x1C) ? 0x1C + rd32(h + 0x1C) : 0;
	loop_samples = rd32(h + 0x20);
	data_off = (version >= 0x150 && rd32(h + 0x34)) ? 0x34 + rd32(h + 0x34) : 0x40;
	// volume modifier (1.60+): 2^(v/32), v -63..192 (0xC1 = -63 … 0xC0 = 192 per the spec)
	if (version >= 0x160 && data_off > 0x7C) {
		int v = h[0x7C];
		if (v > 192) v -= 256;
		if (v == -63) v = -64;
		master = 0.5f * powf(2.0f, v / 32.0f);
	}
	if (data_off > n) { err = "Damaged VGM file"; return false; }
	const uint32_t hlen = data_off;
	for (auto& hc : HEADER_CHIPS) {
		if ((uint32_t)hc.off + 4 > hlen) continue;
		uint32_t clk = rd32(h + hc.off);
		if (!(clk & 0x3FFFFFFF)) continue;
		const int type = type_of(hc.off);
		const bool dual = clk & 0x40000000;
		for (int s = 0; s < (dual ? 2 : 1); s++) {
			Chip* c = make_chip(type, clk & 0xBFFFFFFF, h, hlen);   // keep bit 31 (chip variant)
			if (!c) {
				if (!s) unsupported.push_back(hc.name);
				break;
			}
			c->name = hc.name;
			add(type, s, c);
		}
	}
	if (!unsupported.empty()) {
		err = "Needs ";
		for (size_t i = 0; i < unsupported.size(); i++) err += (i ? ", " : "") + unsupported[i];
		return false;
	}
	if (chips.empty()) { err = "No sound chips in this file"; return false; }
	if (voice_names.size() > MAX_VOICES) voice_names.resize(MAX_VOICES);
	restart();
	return true;
}

void Player::restart() {
	for (auto c : chips) c->reset();
	blocks.clear();
	for (auto& s : streams) s = Stream();
	pc = data_off; wait = 0; played = 0; loops = 0; ended = false; pcm_bank_pos = 0;
}

static int cmd_len(uint8_t c) {
	if (c >= 0x30 && c <= 0x3F) return 2;
	if (c >= 0x40 && c <= 0x4E) return 3;
	if (c == 0x4F || c == 0x50) return 2;
	if (c >= 0x51 && c <= 0x5F) return 3;
	if (c == 0x61) return 3;
	if (c == 0x62 || c == 0x63 || c == 0x66) return 1;
	if (c == 0x68) return 12;
	if (c >= 0x70 && c <= 0x8F) return 1;
	switch (c) { case 0x90: case 0x91: case 0x95: return 5; case 0x92: return 6; case 0x93: return 11; case 0x94: return 2; }
	if (c >= 0xA0 && c <= 0xBF) return 3;
	if (c >= 0xC0 && c <= 0xDF) return 4;
	if (c >= 0xE0) return 5;
	return 1;
}

// ROM/RAM data block type -> chip type
static int rom_chip(int t) {
	switch (t) {
		case 0x80: return T_SPCM; case 0x81: return T_OPNA; case 0x82: case 0x83: return T_OPNB; case 0x84: case 0x87: return T_OPL4;
		case 0x85: return T_OPX; case 0x86: return T_YMZ; case 0x88: return T_Y8950; case 0x89: return T_MPCM; case 0x8A: return T_UPD;
		case 0x8B: return T_OKI95; case 0x8C: return T_K539; case 0x8D: return T_C140; case 0x8E: return T_K260; case 0x8F: return T_QS;
		case 0x90: return T_ES06; case 0x91: return T_X1; case 0x92: return T_C352; case 0x93: return T_GA20;
		case 0xC0: return T_RF68; case 0xC1: return T_RF164; case 0xC2: return T_NES; case 0xE0: return T_SCSP; case 0xE1: return T_ES03;
	}
	return -1;
}

void Player::run_commands() {
	const uint8_t* d = data.data();
	const uint32_t n = (uint32_t)data.size();
	while (wait <= 0 && !ended) {
		if (pc >= n) { ended = true; break; }
		const uint8_t c = d[pc];
		const uint8_t* a = d + pc + 1;
		int len = cmd_len(c);
		if (pc + len > n && c != 0x67) { ended = true; break; }
		Chip* ch;
		switch (c) {
			case 0x61: wait += rd16(a); break;
			case 0x62: wait += 735; break;
			case 0x63: wait += 882; break;
			case 0x66:
				if (loop_off && loop_off < n && loop_off >= data_off) { pc = loop_off; loops++; continue; }
				ended = true; continue;
			case 0x67: {
				if (pc + 7 > n) { ended = true; continue; }
				const uint8_t type = a[1];
				uint32_t size = rd32(a + 2);
				const int second = size >> 31 & 1;
				size &= 0x7FFFFFFF;
				const uint8_t* p = a + 6;
				if (pc + 7 + size > n) { ended = true; continue; }
				if (type < 0x40) {
					blocks.push_back({type, (uint32_t)(p - d), size});
				} else if (type >= 0x80 && type < 0xC0 && size >= 8) {
					if ((ch = chip_for(rom_chip(type), second))) ch->block(type, rd32(p), rd32(p + 4), p + 8, size - 8);
				} else if (type >= 0xC0 && type < 0xE0 && size >= 2) {
					if ((ch = chip_for(rom_chip(type), second))) ch->block(type, 0, rd16(p), p + 2, size - 2);
				} else if (type >= 0xE0 && size >= 4) {
					if ((ch = chip_for(rom_chip(type), second))) ch->block(type, 0, rd32(p), p + 4, size - 4);
				}
				pc += 7 + size;
				continue;
			}
			case 0x68: {   // PCM RAM write from a data block: 0x68 0x66 cc oo oo oo dd dd dd ss ss ss
				const uint8_t type = a[1];
				uint32_t src = a[2] | a[3] << 8 | a[4] << 16, dst = a[5] | a[6] << 8 | a[7] << 16, sz = a[8] | a[9] << 8 | a[10] << 16;
				if (!sz) sz = 0x1000000;
				uint32_t at = 0;
				for (auto& b : blocks) if (b.type == type) {
					if (src < at + b.len) {
						uint32_t o = src - at, k = b.len - o < sz ? b.len - o : sz;
						int ct = type == 0x01 ? T_RF68 : type == 0x02 ? T_RF164 : type == 0x07 ? T_NES : type == 0x06 ? T_SCSP : -1;
						if ((ch = chip_for(ct, 0))) ch->ram(dst, d + b.off + o, k);
						break;
					}
					at += b.len;
				}
				break;
			}
			case 0x90: { Stream& s = streams[a[0]]; s.chip = a[1] & 0x7F; s.base = a[1] >> 7; s.port = a[2]; s.reg = a[3]; break; }
			case 0x91: { Stream& s = streams[a[0]]; s.bank = a[1]; s.step = a[2] ? a[2] : 1; s.mode = a[3]; break; }
			case 0x92: streams[a[0]].freq = rd32(a + 1); break;
			case 0x93: case 0x95: {
				Stream& s = streams[a[0]];
				uint32_t start, len = 0; int lmode;
				if (c == 0x93) { start = rd32(a + 1); lmode = a[5]; len = rd32(a + 6); }
				else {
					// block id -> start/length within that type's concatenated blocks
					int id = rd16(a + 1), k = 0; uint32_t at = 0; start = 0; lmode = 3;
					for (auto& b : blocks) if (b.type == s.bank) { if (k++ == id) { start = at; len = b.len; break; } at += b.len; }
					if (a[3] & 1) lmode |= 0x80;   // loop
				}
				if (c == 0x95) {   // a whole block, optionally looping
					s.pos = start; s.left = len / (s.step ? s.step : 1);
					s.start = s.pos; s.len = s.left; s.mode = a[3] & 1; s.on = s.freq > 0; s.acc = 0;
					break;
				}
				if (start != 0xFFFFFFFF) s.pos = start;
				const int m = lmode & 0x0F;
				s.left = m == 1 ? len : m == 2 ? (uint32_t)((uint64_t)len * s.freq / 1000) : m == 3 ? 0xFFFFFFFF : len;
				if (m == 3) {   // play until the end of the data
					uint32_t at = 0, sum = 0; for (auto& b : blocks) if (b.type == s.bank) sum += b.len; (void)at;
					s.left = sum > s.pos ? (sum - s.pos) / (s.step ? s.step : 1) : 0;
				}
				s.start = s.pos; s.len = s.left; s.mode = (lmode & 0x80) ? 1 : 0;
				s.on = s.freq > 0; s.acc = 0;
				break;
			}
			case 0x94: if (a[0] == 0xFF) for (auto& s : streams) s.on = false; else streams[a[0]].on = false; break;
			case 0xE0: pcm_bank_pos = rd32(a); break;
			default:
				if (c >= 0x70 && c <= 0x7F) { wait += (c & 15) + 1; break; }
				if (c >= 0x80 && c <= 0x8F) {   // YM2612 DAC sample from block type 0, then wait
					uint32_t at = 0;
					for (auto& b : blocks) if (b.type == 0) {
						if (pcm_bank_pos < at + b.len) { if ((ch = chip_for(T_OPN2, 0))) ch->write(0, 0x2A, d[b.off + pcm_bank_pos - at]); break; }
						at += b.len;
					}
					pcm_bank_pos++;
					wait += c & 15;
					break;
				}
				if (c == 0x50 || c == 0x30) { if ((ch = chip_for(T_SN, c == 0x30))) ch->write(0, 0, a[0]); break; }
				if (c == 0x4F || c == 0x3F) { if ((ch = chip_for(T_SN, c == 0x3F))) ch->write(1, 0, a[0]); break; }
				if ((c >= 0x51 && c <= 0x5F) || (c >= 0xA1 && c <= 0xAF)) {
					static const int8_t T[16] = {-1, T_OPLL, T_OPN2, T_OPN2, T_OPM, T_OPN, T_OPNA, T_OPNA, T_OPNB, T_OPNB, T_OPL2, T_OPL, T_Y8950, T_YMZ, T_OPL3, T_OPL3};
					static const int8_t P[16] = {0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0, 0, 1};
					const int lo = c & 15;
					if ((ch = chip_for(T[lo], c >= 0xA0))) ch->write(P[lo], a[0], a[1]);
					break;
				}
				if (c == 0xA0) { if ((ch = chip_for(T_AY, a[0] >> 7))) ch->write(0, a[0] & 0x7F, a[1]); break; }
				if (c >= 0xB0 && c <= 0xBF) {
					static const int8_t T[16] = {T_RF68, T_RF164, T_PWM, T_GB, T_NES, T_MPCM, T_UPD, T_OKI58, T_OKI95, T_HUC, T_K260, T_POKEY, T_WS, T_SAA, T_ES06, T_GA20};
					if (c == 0xB2) { if ((ch = chip_for(T_PWM, 0))) ch->write(0, a[0] >> 4, (a[0] & 15) << 8 | a[1]); break; }
					if ((ch = chip_for(T[c & 15], a[0] >> 7))) ch->write(0, a[0] & 0x7F, a[1]);
					break;
				}
				if (c >= 0xC0 && c <= 0xC8) {
					const uint16_t ad = a[0] << 8 | a[1];   // big-endian for most of these…
					switch (c) {
						case 0xC0: if ((ch = chip_for(T_SPCM, a[1] >> 7))) ch->write(0, rd16(a) & 0x7FFF, a[2]); break;
						case 0xC1: if ((ch = chip_for(T_RF68, 0))) ch->write(1, rd16(a), a[2]); break;
						case 0xC2: if ((ch = chip_for(T_RF164, 0))) ch->write(1, rd16(a), a[2]); break;
						case 0xC3: if ((ch = chip_for(T_MPCM, a[0] >> 7))) ch->write(1, a[0] & 0x7F, rd16(a + 1)); break;
						case 0xC4: if ((ch = chip_for(T_QS, 0))) ch->write(0, a[2], ad); break;
						case 0xC5: if ((ch = chip_for(T_SCSP, a[0] >> 7))) ch->write(0, ad & 0x7FFF, a[2]); break;
						case 0xC6: if ((ch = chip_for(T_WS, 0))) ch->write(1, ad, a[2]); break;
						case 0xC7: if ((ch = chip_for(T_VSU, 0))) ch->write(0, ad, a[2]); break;
						case 0xC8: if ((ch = chip_for(T_X1, a[0] >> 7))) ch->write(0, ad & 0x7FFF, a[2]); break;
					}
					break;
				}
				if (c >= 0xD0 && c <= 0xD6) {
					switch (c) {
						case 0xD0: if ((ch = chip_for(T_OPL4, a[0] >> 7))) ch->write(a[0] & 0x7F, a[1], a[2]); break;
						case 0xD1: if ((ch = chip_for(T_OPX, a[0] >> 7))) ch->write(a[0] & 0x7F, a[1], a[2]); break;
						case 0xD2: if ((ch = chip_for(T_SCC, a[0] >> 7))) ch->write(a[0] & 0x7F, a[1], a[2]); break;
						case 0xD3: if ((ch = chip_for(T_K539, a[0] >> 7))) ch->write(0, (a[0] & 0x7F) << 8 | a[1], a[2]); break;
						case 0xD4: if ((ch = chip_for(T_C140, a[0] >> 7))) ch->write(0, (a[0] & 0x7F) << 8 | a[1], a[2]); break;
						case 0xD5: if ((ch = chip_for(T_ES03, a[0] >> 7))) ch->write(a[0] & 0x7F, a[1], a[2]); break;
						case 0xD6: if ((ch = chip_for(T_ES06, a[0] >> 7))) ch->write(1, a[0] & 0x7F, a[1] << 8 | a[2]); break;
					}
					break;
				}
				if (c == 0xE1) { if ((ch = chip_for(T_C352, a[0] >> 7))) ch->write(0, (a[0] & 0x7F) << 8 | a[1], a[2] << 8 | a[3]); break; }
				break;   // unknown: skipped by its length
		}
		pc += len;
	}
}

// DAC streams: feed a chip register from a data block at a fixed rate
void Player::stream_tick(int n) {
	for (auto& s : streams) {
		if (!s.on || s.chip < 0) continue;
		Chip* ch = chip_for(s.chip, s.base);
		if (!ch) { s.on = false; continue; }
		s.acc += (double)s.freq * n / VGM_RATE;
		while (s.acc >= 1.0 && s.on) {
			s.acc -= 1.0;
			if (!s.left) {
				if (s.mode) { s.pos = s.start; s.left = s.len; } else { s.on = false; break; }
			}
			uint32_t at = 0; bool got = false; uint8_t v = 0;
			for (auto& b : blocks) if (b.type == s.bank) {
				if (s.pos < at + b.len) { v = data[b.off + s.pos - at]; got = true; break; }
				at += b.len;
			}
			if (!got) { s.on = false; break; }
			ch->write(s.port, s.reg, v);
			s.pos += s.step; s.left--;
		}
	}
}

void Player::render(int n, float* L, float* R, float** vo) {
	memset(L, 0, n * sizeof(float)); memset(R, 0, n * sizeof(float));
	const int V = voices();
	if (vo) for (int v = 0; v < V; v++) memset(vo[v], 0, n * sizeof(float));
	bool streaming = false;
	for (auto& s : streams) if (s.on) { streaming = true; break; }
	int done = 0;
	// a chip's voices past the scope limit still play; their scope copies go to a scratch buffer
	static std::vector<float> spare; if (spare.size() < (size_t)n) spare.resize(n);
	float* vtmp[64];
	while (done < n) {
		if (wait <= 0 && !ended) run_commands();
		if (ended && wait <= 0) break;
		int seg = n - done;
		if (wait > 0 && wait < seg) seg = (int)wait;
		if (streaming) {
			streaming = false;
			for (auto& s : streams) if (s.on) streaming = true;
			if (streaming && seg > 8) seg = 8;   // stream bytes land close to their time
		}
		if (vo) memset(spare.data(), 0, seg * sizeof(float));
		for (size_t c = 0; c < chips.size(); c++) {
			float** cv = nullptr;
			const int v0 = chip_voice0[c];
			if (vo && chips[c]->voice.size() <= 64) {
				for (size_t v = 0; v < chips[c]->voice.size(); v++) vtmp[v] = v0 + (int)v < MAX_VOICES ? vo[v0 + v] + done : spare.data();
				cv = vtmp;
			}
			chips[c]->render(seg, L + done, R + done, cv, v0 < 64 ? mute >> v0 : 0);
		}
		if (streaming) stream_tick(seg);
		wait -= seg; done += seg; played += seg;
	}
	for (int i = 0; i < n; i++) { L[i] *= master; R[i] *= master; }
	if (vo) for (int v = 0; v < V; v++) for (int i = 0; i < n; i++) vo[v][i] *= master;
	// fade out
	if (fade_start >= 0) {
		for (int i = 0; i < n; i++) {
			int64_t t = (int64_t)(played - (n - i)) - fade_start;
			if (t <= 0) continue;
			float g = t >= fade_len ? 0.f : 1.f - (float)t / fade_len;
			g *= g;
			L[i] *= g; R[i] *= g;
			if (vo) for (int v = 0; v < V; v++) vo[v][i] *= g;
		}
		if ((int64_t)played - fade_start >= fade_len) ended = true;
	}
}

void Player::seek_samples(uint64_t s) {
	if (s < played) restart();
	static float l[2048], r[2048];
	while (played < s && !ended) {
		uint64_t k = s - played; if (k > 2048) k = 2048;
		render((int)k, l, r, nullptr);
	}
}

}  // namespace rvgm
