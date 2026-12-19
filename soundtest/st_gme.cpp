// Sound Test: a small C interface over Game_Music_Emu (libgme, LGPL-2.1+) for the browser.
// RcadeStation's own code; libgme itself is built unmodified (see build.sh).
//
// One "player" plays one music file. It renders stereo for the speakers and, when asked,
// one mono waveform per sound-chip voice for the channel scopes:
//  - chips gme can split itself (NES, Game Boy, PC Engine, Master System PSG, MSX, Atari, AY)
//    render in multi-channel mode: one emulator, eight separate voice outputs;
//  - the rest (SNES SPC, Genesis FM) get "solo" copies, each with one voice unmuted.
//    That costs one extra emulator per voice, so the page only asks for it on capable devices.
#include "gme.h"
#include "vgm/vgm.h"
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <math.h>

#define MAXV 8
#define VMAX rvgm::MAX_VOICES
#define CHUNK 1024

struct St {
	Music_Emu* main;      // what you hear (single or multi channel)
	Music_Emu* solo[MAXV];
	int multi;            // main renders 8 stereo voice channels
	int nsolo;
	int voices;
	int rate;
	int track;
	int mask;   // voices muted in what you hear
	short buf[CHUNK * 16];
	short sbuf[CHUNK * 2];
	const void* data; long size;
	char err[256];
	// VGM files with chips libgme lacks: our own engine at 44.1 kHz, resampled to `rate`
	rvgm::Player* vgm;
	float vL[CHUNK], vR[CHUNK], vV[VMAX][CHUNK];
	int vHave, vAt;           // samples in the buffers, next one to use
	double vPos;              // 0..1 between prev and cur
	float pL, pR, cL, cR, pV[VMAX], cV[VMAX];
};

// VGM files libgme can play itself: only these chips (header clock offsets)
static int gme_can_play_vgm(const unsigned char* d, long n) {
	if (n < 0x40) return 1;
	unsigned ver = d[8] | d[9] << 8 | d[10] << 16 | (unsigned)d[11] << 24;
	unsigned end = 0x40;
	if (ver >= 0x150 && n >= 0x38) { unsigned rel = d[0x34] | d[0x35] << 8 | d[0x36] << 16 | (unsigned)d[0x37] << 24; if (rel) end = 0x34 + rel; }
	// YM2413 (0x10): this libgme build has no OPLL (its stub plays nothing), our engine has ymfm's
	{ unsigned v = d[0x10] | d[0x11] << 8 | d[0x12] << 16 | (unsigned)d[0x13] << 24; if (v & 0x3FFFFFFF) return 0; }
	for (unsigned off = 0x14; off + 4 <= end && off + 4 <= (unsigned)n; off += 4) {
		if (off == 0x14 || off == 0x18 || off == 0x1C || off == 0x20 || off == 0x24 || off == 0x28 || off == 0x34 || (off >= 0x78 && off <= 0x7C)) continue;
		if (off == 0x2C) continue;   // YM2612
		if (off == 0x3C) continue;   // SegaPCM interface register, not a clock
		unsigned v = d[off] | d[off + 1] << 8 | d[off + 2] << 16 | (unsigned)d[off + 3] << 24;
		if (v & 0x3FFFFFFF) return 0;
	}
	return 1;
}

static char g_err[256];

static void set_err(St* s, const char* e) {
	char* d = s ? s->err : g_err;
	strncpy(d, e ? e : "", 255); d[255] = 0;
}

static Music_Emu* open_emu(const void* data, long size, int rate, int multi) {
	gme_type_t t = 0;
	const char* ext = gme_identify_header(data);
	if (ext && *ext) t = gme_identify_extension(ext);
	if (!t) return 0;
	Music_Emu* e = multi ? gme_new_emu_multi_channel(t, rate) : gme_new_emu(t, rate);
	if (!e) return 0;
	if (gme_load_data(e, data, size)) { gme_delete(e); return 0; }
	return e;
}

// The FM chips clear their mute settings when a track (re)starts, so masks are re-applied
// after every start and seek.
static void remute(St* s) {
	gme_mute_voices(s->main, s->mask);
	for (int i = 0; i < s->nsolo; i++) gme_mute_voices(s->solo[i], ~(1 << i));
}

extern "C" {

const char* st_error(St* s) { return s ? s->err : g_err; }

// data must stay valid while the player lives (we keep our own copy)
St* st_open(const void* data, long size, int rate) {
	St* s = (St*)calloc(1, sizeof(St));
	if (!s) return 0;
	const unsigned char* d = (const unsigned char*)data;
	if (size >= 4 && !memcmp(d, "Vgm ", 4) && !gme_can_play_vgm(d, size)) {
		s->vgm = new rvgm::Player();
		std::string err;
		if (!s->vgm->open(d, size, err)) {
			set_err(0, err.c_str());
			delete s->vgm; free(s); return 0;
		}
		s->rate = rate; s->voices = s->vgm->voices(); s->track = 0;
		s->vPos = 1.0;
		return s;
	}
	void* copy = malloc(size);
	if (!copy) { free(s); return 0; }
	memcpy(copy, data, size);
	s->data = copy; s->size = size; s->rate = rate;
	s->main = open_emu(copy, size, rate, 1);
	if (s->main && !gme_multi_channel(s->main)) { gme_delete(s->main); s->main = 0; }
	if (s->main) s->multi = 1;
	else s->main = open_emu(copy, size, rate, 0);
	if (!s->main) {
		set_err(0, "Not a music file Sound Test can play");
		free(copy); free(s); return 0;
	}
	gme_ignore_silence(s->main, 0);
	s->track = -1;
	s->voices = gme_voice_count(s->main);
	if (s->voices > MAXV) s->voices = MAXV;
	return s;
}

void st_close(St* s) {
	if (!s) return;
	if (s->vgm) { delete s->vgm; free(s); return; }
	if (s->main) gme_delete(s->main);
	for (int i = 0; i < s->nsolo; i++) if (s->solo[i]) gme_delete(s->solo[i]);
	free((void*)s->data);
	free(s);
}

int st_multi(St* s) { return s->vgm ? 1 : s->multi; }
int st_track_count(St* s) { return s->vgm ? 1 : gme_track_count(s->main); }
int st_voice_count(St* s) { return s->voices; }
const char* st_voice_name(St* s, int i) { return s->vgm ? s->vgm->voice_names[i].c_str() : gme_voice_name(s->main, i); }
const char* st_type(St* s) { return s->vgm ? "VGM" : gme_type_system(gme_type(s->main)); }

// Track info as one string, fields separated by \x1f:
// length, intro, loop, play_length, fade, system, game, song, author, copyright, comment, dumper
static char g_info[4096];
const char* st_info(St* s, int track) {
	if (s->vgm) {
		int ms = (int)((uint64_t)s->vgm->total * 1000 / rvgm::VGM_RATE);
		snprintf(g_info, sizeof g_info, "%d\x1f%d\x1f%d\x1f%d\x1f-1\x1f\x1f\x1f\x1f\x1f\x1f\x1f", ms, -1, -1, ms);
		return g_info;
	}
	gme_info_t* i = 0;
	if (gme_track_info(s->main, &i, track) || !i) { g_info[0] = 0; return g_info; }
	char num[96];
	snprintf(num, sizeof num, "%d\x1f%d\x1f%d\x1f%d\x1f%d", i->length, i->intro_length, i->loop_length, i->play_length, i->fade_length);
	snprintf(g_info, sizeof g_info, "%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s",
		num, i->system, i->game, i->song, i->author, i->copyright, i->comment, i->dumper);
	gme_free_info(i);
	return g_info;
}

// Solo copies for chips that can't split their voices (only made when scopes are wanted).
int st_enable_solo(St* s, int on) {
	if (s->multi || s->vgm) return 1;
	if (!on) {
		for (int i = 0; i < s->nsolo; i++) if (s->solo[i]) gme_delete(s->solo[i]);
		s->nsolo = 0;
		return 1;
	}
	if (s->nsolo) return 1;
	for (int i = 0; i < s->voices; i++) {
		Music_Emu* e = open_emu(s->data, s->size, s->rate, 0);
		if (!e) break;
		gme_ignore_silence(e, 1);
		gme_mute_voices(e, ~(1 << i));
		if (s->track >= 0) { gme_start_track(e, s->track); gme_seek(e, gme_tell(s->main)); }
		s->solo[s->nsolo++] = e;
	}
	remute(s);
	return s->nsolo == s->voices;
}

int st_start(St* s, int track) {
	if (s->vgm) { s->vgm->restart(); s->vHave = s->vAt = 0; s->vPos = 1.0; return 1; }
	gme_err_t e = gme_start_track(s->main, track);
	if (e) { set_err(s, e); return 0; }
	s->track = track;
	for (int i = 0; i < s->nsolo; i++) gme_start_track(s->solo[i], track);
	remute(s);
	return 1;
}

void st_seek(St* s, int ms) {
	if (s->vgm) { s->vgm->seek_samples((uint64_t)ms * rvgm::VGM_RATE / 1000); s->vHave = s->vAt = 0; return; }
	gme_seek(s->main, ms);
	for (int i = 0; i < s->nsolo; i++) gme_seek(s->solo[i], ms);
	remute(s);
}

int st_tell(St* s) { return s->vgm ? (int)(s->vgm->played * 1000 / rvgm::VGM_RATE) : gme_tell(s->main); }
int st_ended(St* s) { return s->vgm ? (s->vgm->ended && s->vAt >= s->vHave) : gme_track_ended(s->main); }
void st_fade(St* s, int start_ms, int len_ms) {
	if (s->vgm) { s->vgm->fade_start = (int64_t)start_ms * rvgm::VGM_RATE / 1000; s->vgm->fade_len = (int64_t)len_ms * rvgm::VGM_RATE / 1000; return; }
	gme_set_fade_msecs(s->main, start_ms, len_ms);
}
void st_mute(St* s, int mask) {
	s->mask = mask;
	if (s->vgm) { s->vgm->mute = (uint32_t)mask; return; }
	gme_mute_voices(s->main, mask);
}
void st_tempo(St* s, double t) {
	if (s->vgm) return;
	gme_set_tempo(s->main, t);
	for (int i = 0; i < s->nsolo; i++) gme_set_tempo(s->solo[i], t);
}
void st_echo(St* s, int off) { if (!s->vgm) gme_disable_echo(s->main, off); }
void st_stereo(St* s, double depth) { if (!s->vgm) gme_set_stereo_depth(s->main, depth); }

// VGM engine output: 44.1 kHz -> rate, linear interpolation (voices too, for the scopes)
static void vgm_render(St* s, float* out, int frames, float* scopes) {
	const double step = (double)rvgm::VGM_RATE / s->rate;
	const int V = s->voices;
	float* vo[VMAX];
	for (int v = 0; v < V; v++) vo[v] = s->vV[v];
	for (int f = 0; f < frames; f++) {
		while (s->vPos >= 1.0) {
			if (s->vAt >= s->vHave) {
				s->vgm->render(CHUNK, s->vL, s->vR, scopes ? vo : nullptr);
				if (!scopes) for (int v = 0; v < V; v++) memset(s->vV[v], 0, sizeof s->vV[v]);
				s->vHave = CHUNK; s->vAt = 0;
			}
			s->pL = s->cL; s->pR = s->cR;
			s->cL = s->vL[s->vAt]; s->cR = s->vR[s->vAt];
			for (int v = 0; v < V; v++) { s->pV[v] = s->cV[v]; s->cV[v] = s->vV[v][s->vAt]; }
			s->vAt++;
			s->vPos -= 1.0;
		}
		const float t = (float)s->vPos, u = 1.f - t;
		float l = s->pL * u + s->cL * t, r = s->pR * u + s->cR * t;
		// soft limiter above 0.8: chips summed can go past full scale
		l = l > 0.8f ? 0.8f + 0.2f * tanhf((l - 0.8f) * 5.f) : l < -0.8f ? -0.8f + 0.2f * tanhf((l + 0.8f) * 5.f) : l;
		r = r > 0.8f ? 0.8f + 0.2f * tanhf((r - 0.8f) * 5.f) : r < -0.8f ? -0.8f + 0.2f * tanhf((r + 0.8f) * 5.f) : r;
		out[f * 2] = l; out[f * 2 + 1] = r;
		if (scopes) for (int v = 0; v < V; v++) scopes[v * frames + f] = s->pV[v] * u + s->cV[v] * t;
		s->vPos += step;
	}
}

// Render `frames` stereo frames into out (float, interleaved L R, -1..1).
// scopes (optional, may be 0): voices x frames floats, one mono waveform per voice.
int st_render(St* s, float* out, int frames, float* scopes) {
	if (s->vgm) { vgm_render(s, out, frames, scopes); return frames; }
	const float k = 1.0f / 32768.0f;
	int done = 0;
	while (done < frames) {
		int n = frames - done; if (n > CHUNK) n = CHUNK;
		if (s->multi) {
			gme_play(s->main, n * 16, s->buf);
			for (int f = 0; f < n; f++) {
				int L = 0, R = 0;
				short* p = s->buf + f * 16;
				for (int v = 0; v < 8; v++) { L += p[v * 2]; R += p[v * 2 + 1]; }
				if (L > 32767) L = 32767; else if (L < -32768) L = -32768;
				if (R > 32767) R = 32767; else if (R < -32768) R = -32768;
				out[(done + f) * 2] = L * k; out[(done + f) * 2 + 1] = R * k;
				if (scopes) for (int v = 0; v < s->voices; v++)
					scopes[v * frames + done + f] = (p[v * 2] + p[v * 2 + 1]) * (0.5f * k);
			}
		} else {
			gme_play(s->main, n * 2, s->buf);
			for (int f = 0; f < n * 2; f++) out[done * 2 + f] = s->buf[f] * k;
			if (scopes) for (int v = 0; v < s->voices; v++) {
				float* d = scopes + v * frames + done;
				if (v < s->nsolo) {
					gme_play(s->solo[v], n * 2, s->sbuf);
					for (int f = 0; f < n; f++) d[f] = (s->sbuf[f * 2] + s->sbuf[f * 2 + 1]) * (0.5f * k);
				} else memset(d, 0, n * sizeof(float));
			}
		}
		done += n;
	}
	return frames;
}

}

