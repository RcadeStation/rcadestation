// Sound Test engine: the player logic shared by the AudioWorklet (st-worklet.js, HTTPS pages)
// and the main-thread fallback (plain-HTTP pages, where browsers don't offer AudioWorklet).
//
// Messages in:  {cmd:"load", id, data:Uint8Array, track, fadeAt, fadeLen, autoplay}
//               {cmd:"play"} {cmd:"pause"} {cmd:"stop"} {cmd:"seek", ms} {cmd:"mute", mask}
//               {cmd:"scopes", on} {cmd:"tempo", value}
// Messages out: {ev:"loaded", id, voices, names, multi, type, tracks, info}
//               {ev:"error", id, message} {ev:"pos", ms} {ev:"ended", id}
//               {ev:"scope", voices, n, data:Float32Array (voices x n), level}
import { StPlayer } from "./st-core.js";

const SCOPE_N = 512;          // points per voice per frame of the display
const SCOPE_EVERY = 1 / 30;   // seconds between scope frames

export class StEngine {
  constructor(st, rate, post) {
    this.st = st; this.rate = rate; this.post = post;
    this.p = null; this.id = 0;
    this.playing = false; this.scopes = false;
    this.ring = null; this.ringPos = 0;
    this.sinceScope = 0; this.sincePos = 0; this.peak = 0;
    this.endedSent = false;
  }

  handle(m) {
    try {
      switch (m.cmd) {
        case "load": {
          if (this.p) { this.p.close(); this.p = null; }
          this.id = m.id; this.endedSent = false;
          const p = new StPlayer(this.st, m.data, this.rate);
          p.start(m.track || 0);
          if (m.fadeAt > 0) p.fade(m.fadeAt, m.fadeLen ?? 8000);
          if (this.scopes) p.scopesOn(true);
          this.p = p;
          this.ring = new Float32Array(p.voices * SCOPE_N * 2);
          this.ringPos = 0;
          this.playing = m.autoplay !== false;
          this.post({ ev: "loaded", id: m.id, voices: p.voices, names: p.voiceNames, multi: p.multi,
            type: p.type, tracks: p.tracks, info: p.info(m.track || 0) });
          break;
        }
        case "play": this.playing = !!this.p; break;
        case "pause": this.playing = false; break;
        case "stop": this.playing = false; if (this.p) { this.p.close(); this.p = null; } break;
        case "seek": if (this.p) { this.p.seek(m.ms); this.endedSent = false; } break;
        case "mute": if (this.p) this.p.mute(m.mask); break;
        case "tempo": if (this.p) this.p.tempo(m.value); break;
        case "scopes": this.scopes = !!m.on; if (this.p) this.p.scopesOn(this.scopes); break;
      }
    } catch (err) {
      this.post({ ev: "error", id: m.id, message: err.message || String(err) });
    }
  }

  // Fill L and R (Float32Arrays of equal length; R may be L for mono).
  render(L, R) {
    const n = L.length;
    if (!this.playing || !this.p) { L.fill(0); if (R !== L) R.fill(0); return; }
    // render in pieces of at most 1024 frames (the wasm side's chunk)
    for (let at = 0; at < n; at += 1024) this.piece(L, R, at, Math.min(1024, n - at));
    this.sinceScope += n / this.rate;
    this.sincePos += n / this.rate;
    if (this.sinceScope >= SCOPE_EVERY) {
      this.sinceScope = 0;
      if (this.scopes && this.ring) {
        const V = this.p.voices, W = SCOPE_N * 2;
        const data = new Float32Array(V * SCOPE_N);
        const start = (this.ringPos - SCOPE_N + W) % W;
        for (let v = 0; v < V; v++)
          for (let i = 0; i < SCOPE_N; i++) data[v * SCOPE_N + i] = this.ring[v * W + ((start + i) % W)];
        this.post({ ev: "scope", voices: V, n: SCOPE_N, data, level: this.peak }, [data.buffer]);
      } else {
        this.post({ ev: "scope", voices: 0, n: 0, data: null, level: this.peak });
      }
      this.peak = 0;
    }
    if (this.sincePos >= 0.25) {
      this.sincePos = 0;
      this.post({ ev: "pos", ms: this.p.tell() });
    }
    if (!this.endedSent && this.p.ended()) {
      this.endedSent = true; this.playing = false;
      this.post({ ev: "ended", id: this.id });
    }
  }

  piece(L, R, at, n) {
    const r = this.p.render(n, this.scopes);
    const lr = r.lr;
    let peak = this.peak;
    for (let i = 0; i < n; i++) {
      const a = lr[i * 2], b = lr[i * 2 + 1];
      L[at + i] = a; if (R !== L) R[at + i] = b;
      const m = a > 0 ? a : -a; if (m > peak) peak = m;
    }
    this.peak = peak;
    if (r.scopes) {
      // per-voice ring of the last SCOPE_N*2 samples (decimated by 2)
      const V = this.p.voices, W = SCOPE_N * 2, sc = r.scopes;
      for (let i = 0; i < n; i += 2) {
        const p = this.ringPos;
        for (let v = 0; v < V; v++) this.ring[v * W + p] = sc[v * n + i];
        this.ringPos = (p + 1) % W;
      }
    }
  }
}
