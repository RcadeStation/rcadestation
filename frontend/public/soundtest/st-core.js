// Sound Test player core: thin JS binding over st.wasm (libgme + st_gme.cpp).
// Used inside the AudioWorklet (st-worklet.js); no DOM, no Emscripten glue.

export async function loadSt(wasmBytes) {
  let mem;
  // the chip code links a little of the C library's file I/O (printf paths it never takes):
  // every WASI import is a harmless stub
  const wasi = new Proxy({}, { get: () => () => 0 });
  const { instance } = await WebAssembly.instantiate(wasmBytes, {
    env: { emscripten_notify_memory_growth() { mem = null; } },
    wasi_snapshot_preview1: wasi,
  });
  const x = instance.exports;
  x._initialize?.();
  const u8 = () => new Uint8Array(x.memory.buffer);
  const str = (p) => {
    if (!p) return "";
    // AudioWorkletGlobalScope has no TextDecoder: decode UTF-8 by hand, Latin-1 if it isn't
    const b = u8(); let e = p; while (b[e]) e++;
    const bytes = b.subarray(p, e);
    try { return decodeURIComponent(escape(String.fromCharCode.apply(null, bytes))); }
    catch { return String.fromCharCode.apply(null, bytes); }
  };
  return { x, u8, str, f32: () => new Float32Array(x.memory.buffer) };
}

const INFO = ["length", "intro", "loop", "playLength", "fade", "system", "game", "song", "author", "copyright", "comment", "dumper"];

export class StPlayer {
  constructor(st, data, rate) {
    this.st = st;
    const { x, u8 } = st;
    const p = x.malloc(data.length);
    u8().set(data, p);
    this.h = x.st_open(p, data.length, rate);
    x.free(p);
    if (!this.h) throw new Error(st.str(x.st_error(0)));
    this.multi = !!x.st_multi(this.h);
    this.voices = x.st_voice_count(this.h);
    this.voiceNames = Array.from({ length: this.voices }, (_, i) => st.str(x.st_voice_name(this.h, i)));
    this.type = st.str(x.st_type(this.h));
    this.tracks = x.st_track_count(this.h);
    this.frames = 0; this.out = 0; this.scopes = 0;
  }
  info(track) {
    const parts = this.st.str(this.st.x.st_info(this.h, track)).split("\x1f");
    const o = {};
    INFO.forEach((k, i) => (o[k] = i < 5 ? Number(parts[i] ?? -1) : (parts[i] || "")));
    return o;
  }
  start(track) { if (!this.st.x.st_start(this.h, track)) throw new Error(this.st.str(this.st.x.st_error(this.h))); }
  seek(ms) { this.st.x.st_seek(this.h, ms); }
  tell() { return this.st.x.st_tell(this.h); }
  ended() { return !!this.st.x.st_ended(this.h); }
  fade(startMs, lenMs = 8000) { this.st.x.st_fade(this.h, startMs, lenMs); }
  mute(mask) { this.st.x.st_mute(this.h, mask); }
  tempo(t) { this.st.x.st_tempo(this.h, t); }
  scopesOn(on) { return !!this.st.x.st_enable_solo(this.h, on ? 1 : 0); }
  // Render n frames. Returns { lr: Float32Array view (interleaved), scopes: Float32Array view | null }.
  // Views point into wasm memory: copy before the next call.
  render(n, withScopes) {
    const { x } = this.st;
    if (n > this.frames) {
      if (this.out) { x.free(this.out); x.free(this.scopes); }
      this.out = x.malloc(n * 8); this.scopes = x.malloc(n * 4 * 32); this.frames = n;
    }
    x.st_render(this.h, this.out, n, withScopes ? this.scopes : 0);
    const f = this.st.f32();
    return {
      lr: f.subarray(this.out >> 2, (this.out >> 2) + n * 2),
      scopes: withScopes ? f.subarray(this.scopes >> 2, (this.scopes >> 2) + n * this.voices) : null,
    };
  }
  close() {
    const { x } = this.st;
    if (this.out) { x.free(this.out); x.free(this.scopes); }
    x.st_close(this.h); this.h = 0;
  }
}
