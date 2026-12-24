// Sound Test engine (page side): one queue for the whole site, so music keeps playing while you
// browse (the mini player), and stops when a game starts. Audio runs in an AudioWorklet
// (public/soundtest/st-worklet.js) on libgme compiled to WebAssembly.

export const snd = $state({
  ready: false,
  loading: false,
  error: "",
  queue: [],           // [{ gid, file, track, song, game, system, author, length, cover }]
  index: -1,
  playing: false,
  pos: 0,              // ms
  dur: 0,              // ms, 0 = unknown
  voices: 0,
  names: [],
  multi: false,
  mask: 0,             // muted voices
  scopes: true,        // channel waveforms wanted
  level: 0,
  repeat: "all",       // off | all | one
  shuffle: false,
  radio: null,         // { gid, name } while a station plays: the queue refills itself
  // a first visit starts at half volume on a computer; phones start at full, since their own
  // volume buttons set the level (half on the slider is a quarter of the output: it follows the ear)
  volume: (() => {
    const v = parseFloat(localStorage.getItem("rcade-st-volume"));
    if (isFinite(v)) return v;
    return typeof matchMedia === "function" && matchMedia("(pointer: coarse)").matches && !matchMedia("(any-hover: hover)").matches ? 1 : 0.5;
  })(),
  muted: localStorage.getItem("rcade-st-muted") === "1",
});

// the slider is linear to the ear: gain follows its square
const gainFor = () => (snd.muted ? 0 : snd.volume * snd.volume);

// Waveforms arrive ~30x a second; kept out of $state so they don't re-render the page.
export const scope = { voices: 0, n: 0, data: null, t: 0 };

let ctx = null, node = null, gain = null, starting = null;
const files = new Map();    // url -> Promise<Uint8Array>
let loadId = 0;

export const current = () => snd.queue[snd.index] || null;

// Recorded audio (a disc's CD audio tracks, ripped to MP3) isn't for the chip engine: an <audio>
// element streams it into the same volume control, so a 5-minute song isn't held decoded in memory.
const isStream = (t) => /\.mp3$/i.test(t?.file || "");
let el = null, elOn = false, analyser = null, levelBuf = null;
function streamEl() {
  if (el) return el;
  el = new Audio();
  el.preload = "auto";
  const srcNode = ctx.createMediaElementSource(el);
  analyser = ctx.createAnalyser();
  analyser.fftSize = 1024;
  levelBuf = new Float32Array(analyser.fftSize);
  srcNode.connect(analyser);
  analyser.connect(gain);
  el.addEventListener("timeupdate", () => {
    if (!elOn) return;
    snd.pos = el.currentTime * 1000;
    analyser.getFloatTimeDomainData(levelBuf);
    let peak = 0;
    for (let i = 0; i < levelBuf.length; i += 4) peak = Math.max(peak, Math.abs(levelBuf[i]));
    snd.level = peak;
  });
  el.addEventListener("loadedmetadata", () => { if (elOn && isFinite(el.duration)) snd.dur = el.duration * 1000; });
  el.addEventListener("ended", () => { if (elOn) next(true); });
  el.addEventListener("error", () => { if (elOn) { snd.loading = false; snd.playing = false; snd.error = "This track couldn't be played."; } });
  return el;
}
function streamOff() {
  elOn = false;
  if (el) { el.pause(); el.removeAttribute("src"); el.load(); }
}

function fileUrl(t) {
  return `/api/soundtest/games/${t.gid}/files/${encodeURIComponent(t.file)}`;
}

async function gunzip(buf) {
  const ds = new DecompressionStream("gzip");
  const out = new Response(new Blob([buf]).stream().pipeThrough(ds));
  return new Uint8Array(await out.arrayBuffer());
}

function fetchFile(t) {
  const url = fileUrl(t);
  if (!files.has(url)) {
    files.set(url, (async () => {
      const r = await fetch(url, { credentials: "same-origin" });
      if (!r.ok) throw new Error("Couldn't load this track.");
      let b = new Uint8Array(await r.arrayBuffer());
      if (b[0] === 0x1f && b[1] === 0x8b) b = await gunzip(b);
      return b;
    })().catch((e) => { files.delete(url); throw e; }));
    if (files.size > 48) files.delete(files.keys().next().value);
  }
  return files.get(url);
}

// AudioWorklet needs a secure page (HTTPS or localhost). On plain HTTP (a LAN address) the same
// engine runs on the page through a ScriptProcessorNode: a little more prone to hiccups while
// the page is busy, but it plays everywhere.
// versioned path (vite.config.js): every build of the player gets fresh URLs
const ST_BASE = `/soundtest/v/${typeof __ST_VER__ === "string" ? __ST_VER__ : "dev"}/`;

async function boot() {
  if (node) return;
  if (starting) return starting;
  starting = (async () => {
    ctx = new AudioContext({ latencyHint: "playback" });
    const wasm = await (await fetch(ST_BASE + "st.wasm")).arrayBuffer();
    gain = ctx.createGain();
    gain.gain.value = gainFor();
    gain.connect(ctx.destination);
    if (ctx.audioWorklet) {
      await ctx.audioWorklet.addModule(ST_BASE + "st-worklet.js");
      const n = new AudioWorkletNode(ctx, "rcade-soundtest", { numberOfInputs: 0, outputChannelCount: [2], processorOptions: { wasm } });
      n.port.onmessage = (e) => onMessage(e.data);
      n.connect(gain);
      node = { port: n.port };
    } else {
      const core = ST_BASE + "st-core.js", eng = ST_BASE + "st-engine.js";
      const [{ loadSt }, { StEngine }] = await Promise.all([import(/* @vite-ignore */ core), import(/* @vite-ignore */ eng)]);
      const st = await loadSt(wasm);
      const engine = new StEngine(st, ctx.sampleRate, (m) => queueMicrotask(() => onMessage(m)));
      const sp = ctx.createScriptProcessor(4096, 0, 2);
      sp.onaudioprocess = (e) => engine.render(e.outputBuffer.getChannelData(0), e.outputBuffer.getChannelData(1));
      sp.connect(gain);
      node = { port: { postMessage: (m) => engine.handle(m) }, keep: sp };
    }
    node.port.postMessage({ cmd: "scopes", on: snd.scopes });
    snd.ready = true;
  })();
  try { await starting; } catch (e) { snd.error = "Sound Test couldn't start audio in this browser."; node = null; throw e; }
  finally { starting = null; }
}

function onMessage(m) {
  switch (m.ev) {
    case "loaded": {
      if (m.id !== loadId) return;
      snd.loading = false; snd.voices = m.voices; snd.names = m.names; snd.multi = m.multi;
      const t = current();
      const info = m.info || {};
      if (t && !t.length && info.playLength > 0) t.length = info.playLength;
      snd.dur = t?.length || info.playLength || 0;
      snd.playing = true;
      if (snd.mask) node.port.postMessage({ cmd: "mute", mask: snd.mask });
      break;
    }
    case "pos": snd.pos = m.ms; break;
    case "scope":
      scope.voices = m.voices; scope.n = m.n; scope.data = m.data; scope.t = performance.now();
      snd.level = m.level;
      break;
    case "ended": if (m.id === loadId) next(true); break;
    case "error":
      snd.loading = false;
      snd.error = m.message || "This track couldn't be played.";
      break;
  }
}

// Plays and skips feed Discover: a track counts as played after 30 s or when it ends,
// as skipped when you move on within 15 s.
let heard = null;
function report(endedNaturally) {
  const h = heard; heard = null;
  if (!h) return;
  const played = endedNaturally || snd.pos >= 30000;
  const skipped = !played && snd.pos < 15000;
  if (!played && !skipped) return;
  fetch("/api/soundtest/plays", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ gid: h.gid, file: h.file, track: Math.max(0, h.track || 0), skipped }) }).catch(() => {});
}

async function loadCurrent(autoplay = true, endedNaturally = false) {
  report(endedNaturally);
  const t = current();
  heard = t;
  if (!t) return;
  snd.error = ""; snd.loading = true; snd.pos = 0; snd.dur = t.length || 0;
  const id = ++loadId;
  try {
    await boot();
    if (ctx.state === "suspended") await ctx.resume();
    if (isStream(t)) {
      node.port.postMessage({ cmd: "stop" });
      const a = streamEl();
      elOn = true;
      a.src = fileUrl(t);
      snd.voices = 0; snd.names = []; snd.multi = false;
      if (autoplay) await a.play();
      if (id !== loadId) return;
      snd.loading = false; snd.playing = autoplay;
      mediaSession(t);
      refillRadio();
      return;
    }
    streamOff();
    const data = await fetchFile(t);
    if (id !== loadId) return;
    // a track without its own length plays its loop twice, then fades (libgme's default)
    const fadeAt = t.length > 0 ? t.length : 0;
    node.port.postMessage({ cmd: "load", id, data, track: Math.max(0, t.track || 0), fadeAt, fadeLen: t.length > 0 ? 6000 : undefined, autoplay });
    mediaSession(t);
    refillRadio();
    // the next one is fetched while this one plays
    const nx = snd.queue[snd.index + 1];
    if (nx && !isStream(nx)) fetchFile(nx).catch(() => {});
  } catch (e) {
    if (id === loadId) { snd.loading = false; snd.error = e.message || "This track couldn't be played."; }
  }
}

export function playList(tracks, i = 0, keepRadio = false) {
  if (!keepRadio) snd.radio = null;
  // tracks for sound chips the player doesn't have yet are left out of the queue
  const start = tracks[i];
  tracks = tracks.filter((t) => !t.unplayable?.length);
  if (!tracks.length) { snd.error = `These tracks need sound chips Sound Test can't play yet (${(start?.unplayable || []).join(", ")}).`; return; }
  i = Math.max(0, tracks.indexOf(start));
  snd.queue = tracks.map((t) => ({ ...t }));
  snd.index = Math.max(0, Math.min(i, tracks.length - 1));
  if (snd.shuffle) shuffleRest();
  return loadCurrent();
}

export function playAt(i) {
  if (i < 0 || i >= snd.queue.length) return;
  snd.index = i;
  return loadCurrent();
}

// ---------------------------------------------------------------- radio
const keyOf = (t) => `${t.gid}|${t.file}|${Math.max(0, t.track || 0)}`;
let refilling = false;

async function radioTracks(gid, exclude) {
  const ex = encodeURIComponent(exclude.slice(-300).join(","));
  const r = await fetch(`/api/soundtest/radio?gid=${gid}&n=40&exclude=${ex}`, { credentials: "same-origin" });
  if (!r.ok) throw new Error("This station is off the air.");
  return r.json();
}

export async function startRadio(gid) {
  const st = await radioTracks(gid, []);
  if (!st.tracks.length) throw new Error("Nothing to play on this station yet.");
  snd.shuffle = false; snd.repeat = "all";
  await playList(st.tracks, 0, true);
  snd.radio = { gid, name: st.name };
}

async function refillRadio() {
  if (!snd.radio || refilling || snd.index < snd.queue.length - 3) return;
  refilling = true;
  try {
    const have = snd.queue.map(keyOf);
    const st = await radioTracks(snd.radio.gid, have);
    let add = st.tracks;
    // a small library runs out of unheard tracks: start over, minus the last few
    if (!add.length) add = (await radioTracks(snd.radio.gid, have.slice(-8))).tracks;
    snd.queue = [...snd.queue, ...add];
    if (snd.queue.length > 400) { const cut = snd.queue.length - 400; snd.queue = snd.queue.slice(cut); snd.index -= cut; }
  } catch {} finally { refilling = false; }
}

export function enqueue(tracks) {
  tracks = tracks.filter((t) => !t.unplayable?.length);
  snd.queue = [...snd.queue, ...tracks.map((t) => ({ ...t }))];
  if (snd.index < 0) { snd.index = 0; loadCurrent(); }
}

export function toggle() {
  if (!node || snd.index < 0) return;
  if (elOn) {
    if (snd.playing) { el.pause(); snd.playing = false; }
    else { ctx.resume(); el.play().catch(() => {}); snd.playing = true; }
  } else if (snd.playing) { node.port.postMessage({ cmd: "pause" }); snd.playing = false; }
  else { ctx.resume(); node.port.postMessage({ cmd: "play" }); snd.playing = true; }
  if ("mediaSession" in navigator) navigator.mediaSession.playbackState = snd.playing ? "playing" : "paused";
}

export function pause() {
  if (node && snd.playing) { if (elOn) el.pause(); else node.port.postMessage({ cmd: "pause" }); snd.playing = false; }
}

export function next(auto = false) {
  if (!snd.queue.length) return;
  if (auto && snd.repeat === "one") return loadCurrent(true, true);
  if (snd.index + 1 < snd.queue.length) { snd.index++; return loadCurrent(true, auto); }
  if (snd.repeat === "all" || !auto) { snd.index = 0; return loadCurrent(true, auto); }
  report(true);
  snd.playing = false;
}

export function prev() {
  if (!snd.queue.length) return;
  if (snd.pos > 3000) return seek(0);
  snd.index = (snd.index - 1 + snd.queue.length) % snd.queue.length;
  return loadCurrent();
}

export function seek(ms) {
  if (!node) return;
  snd.pos = Math.max(0, ms);
  if (elOn) el.currentTime = snd.pos / 1000;
  else node.port.postMessage({ cmd: "seek", ms: snd.pos });
}

export function stop() {
  report(false);
  snd.radio = null;
  if (node) node.port.postMessage({ cmd: "stop" });
  streamOff();
  snd.playing = false; snd.queue = []; snd.index = -1; snd.pos = 0; snd.dur = 0; snd.voices = 0;
  if ("mediaSession" in navigator) navigator.mediaSession.metadata = null;
}

export function muteVoice(i) {
  snd.mask ^= 1 << i;
  node?.port.postMessage({ cmd: "mute", mask: snd.mask });
}

export function soloVoice(i) {
  const only = ~(1 << i) & ((1 << snd.voices) - 1);
  snd.mask = snd.mask === only ? 0 : only;
  node?.port.postMessage({ cmd: "mute", mask: snd.mask });
}

export function setScopes(on) {
  snd.scopes = on;
  node?.port.postMessage({ cmd: "scopes", on });
}

export function setVolume(v) {
  snd.volume = Math.max(0, Math.min(1, v));
  if (snd.volume > 0) snd.muted = false;
  localStorage.setItem("rcade-st-volume", String(snd.volume));
  localStorage.setItem("rcade-st-muted", snd.muted ? "1" : "0");
  if (gain) gain.gain.setTargetAtTime(gainFor(), ctx.currentTime, 0.02);
}

export function toggleMute() {
  snd.muted = !snd.muted;
  localStorage.setItem("rcade-st-muted", snd.muted ? "1" : "0");
  if (gain) gain.gain.setTargetAtTime(gainFor(), ctx.currentTime, 0.02);
}

function shuffleRest() {
  const head = snd.queue.slice(0, snd.index + 1), rest = snd.queue.slice(snd.index + 1);
  for (let i = rest.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [rest[i], rest[j]] = [rest[j], rest[i]]; }
  snd.queue = [...head, ...rest];
}

export function setShuffle(on) {
  snd.shuffle = on;
  if (on) shuffleRest();
}

function mediaSession(t) {
  if (!("mediaSession" in navigator)) return;
  const art = t.cover ? [{ src: `/media/${t.cover}`, sizes: "512x512" }] : [];
  navigator.mediaSession.metadata = new MediaMetadata({ title: t.song || "Track", artist: t.author || t.game || "", album: t.game || "", artwork: art });
  navigator.mediaSession.playbackState = "playing";
  const set = (a, f) => { try { navigator.mediaSession.setActionHandler(a, f); } catch {} };
  set("play", () => { if (!snd.playing) toggle(); });
  set("pause", () => { if (snd.playing) toggle(); });
  set("nexttrack", () => next());
  set("previoustrack", () => prev());
  set("seekto", (d) => seek(d.seekTime * 1000));
}

export function fmt(ms) {
  if (!(ms > 0)) return "--:--";
  const s = Math.floor(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

// Short names for the scope labels, in the style of a tracker.
export function voiceTag(name, i) {
  if (/^[A-Z][A-Z0-9-]*\d'?$/.test(name || "")) return name;   // already short (VGM engine: FM1, PCM12, SQ1')
  const n = (name || "").toLowerCase();
  const map = [["square 1", "SQ1"], ["square 2", "SQ2"], ["triangle", "TRI"], ["noise", "NOI"], ["dmc", "DMC"], ["wave", "WAV"],
    ["pcm", "PCM"], ["psg", "PSG"], ["fm ", "FM"], ["dac", "DAC"]];
  for (const [k, v] of map) if (n.startsWith(k)) return k === "fm " ? `FM${n.slice(3)}` : v;
  return (name || `CH${i + 1}`).toUpperCase().replace(/\s+/g, "").slice(0, 6);
}
