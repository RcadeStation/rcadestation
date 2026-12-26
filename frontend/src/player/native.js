// The desktop app's built-in engine, behind the same calls the player makes to
// EmulatorJS (emu.*, emu.gameManager.*), so Player.svelte's menus work as they
// do in the browser. The app runs the core natively and draws the game in a
// layer under this page; the page leaves the game's area see-through and tells
// the app where it is. Controllers and the keyboard are read here, through the
// player's own mapping (emu.controls), and sent to the app as RetroPad buttons.
import { readLabel } from "../lib/padfix.js";

/** The app's engine calls (desktop/ui/bridge.js), when this page runs in the app. */
export function nativeEngine() {
  try {
    const b = window.rcadeDesktop || window.parent?.rcadeDesktop;
    // WebRTC for netplay, watching and the link cable: Linux's web view has none (the app's
    // stand-in, made in this frame)
    if (b && typeof window.RTCPeerConnection === "undefined") b.installRtc?.(window);
    return b?.engine ? b.engine : null;
  } catch { return null; }
}

// EmulatorJS's keyboard names (lib/prefs.js KEYBOARD) from KeyboardEvent.key
function keyName(e) {
  const k = e.key;
  const named = { ArrowUp: "up arrow", ArrowDown: "down arrow", ArrowLeft: "left arrow", ArrowRight: "right arrow",
    Enter: "enter", Tab: "tab", " ": "space", Shift: "shift", Control: "ctrl", Alt: "alt", Backspace: "backspace", Escape: "escape" };
  return named[k] || (k.length === 1 ? k.toLowerCase() : k.toLowerCase());
}

// Cores that take the computer's keyboard as it is (EmulatorJS's "Direct Keyboard Input", on
// for cores whose meta says useKeyboard: cores/meta/*.json). There the keys go to the
// computer, not to the pad mapping, as in the browser.
const KEYBOARD_CORES = new Set(["cap32"]);

// libretro's key numbers (RETROK_) from KeyboardEvent.code, as RetroArch's web input driver
// (rwebinput) maps them
const RETROK = (() => {
  const m = { Backspace: 8, Tab: 9, Enter: 13, Pause: 19, Escape: 27, Space: 32, Quote: 39, Comma: 44, Minus: 45,
    Period: 46, Slash: 47, Semicolon: 59, Equal: 61, BracketLeft: 91, Backslash: 92, BracketRight: 93, Backquote: 96,
    Delete: 127, NumpadDecimal: 266, NumpadDivide: 267, NumpadMultiply: 268, NumpadSubtract: 269, NumpadAdd: 270,
    NumpadEnter: 271, NumpadEqual: 272, ArrowUp: 273, ArrowDown: 274, ArrowRight: 275, ArrowLeft: 276, Insert: 277,
    Home: 278, End: 279, PageUp: 280, PageDown: 281, NumLock: 300, CapsLock: 301, ScrollLock: 302, ShiftRight: 303,
    ShiftLeft: 304, ControlRight: 305, ControlLeft: 306, AltRight: 307, AltLeft: 308, MetaRight: 309, MetaLeft: 310,
    ContextMenu: 319, PrintScreen: 316, IntlBackslash: 323 };
  for (let i = 0; i < 26; i++) m["Key" + String.fromCharCode(65 + i)] = 97 + i;
  for (let i = 0; i < 10; i++) { m["Digit" + i] = 48 + i; m["Numpad" + i] = 256 + i; }
  for (let i = 1; i <= 15; i++) m["F" + i] = 281 + i;
  return m;
})();
const keyMods = (e) => (e.shiftKey ? 1 : 0) | (e.ctrlKey ? 2 : 0) | (e.altKey ? 4 : 0) | (e.metaKey ? 8 : 0)
  | (e.getModifierState?.("NumLock") ? 16 : 0) | (e.getModifierState?.("CapsLock") ? 32 : 0) | (e.getModifierState?.("ScrollLock") ? 64 : 0);

/** EmulatorJS's own shader presets (window.EJS_SHADERS, from its shaders.js), loaded once. */
let builtin = null;
function builtinShaders() {
  if (window.EJS_SHADERS) return Promise.resolve(window.EJS_SHADERS);
  builtin ??= new Promise((resolve) => {
    const s = document.createElement("script");
    s.src = "/ejs/data/src/shaders.js";
    s.onload = () => resolve(window.EJS_SHADERS || {});
    s.onerror = () => resolve({});
    document.head.appendChild(s);
  });
  return builtin;
}

/** Start the game in the app's engine; resolves to an EmulatorJS-like object once its first frame is drawn. */
export async function loadNative({ engine, cfg, controls, options, volume, saveBytes, saveName, hooks, element, netplay = false, linkGames = null, onlineSave = false, adhoc = null }) {
  const host = document.querySelector(element);
  const held = new Set();                 // keyboard keys down (EmulatorJS names)
  const touch = [0, 0, 0, 0];             // buttons pressed from the page (touch, netplay): simulateInput
  const touchAxes = [[0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]];
  let discs = { count: 0, current: 0 };
  let thumbNow = null, thumbTimer = 0;
  const stepVals = [0, 1, 2, 3].map(() => new Int16Array(24));   // netplay: what simulateInput was last told
  let info = null, paused = false, frame = 0, ff = 1, ffRatio = 3, lastSent = "", raf = 0, gone = false;

  document.documentElement.classList.add("native-play");
  window.parent?.postMessage?.({ type: "rcade:native-layer", on: true }, location.origin);

  const emu = {
    started: false,
    canvas: null,
    controls,
    defaultCoreOpts: {},
    fileName: cfg.rom_name,
    gamepad: null,
    // the last bytes of the game the engine loaded (a cartridge footer: WonderSwan's upright flag)
    readRomTail: async (n) => new Uint8Array(await engine.romTail(n)),
    gamepadSelection: null,
    enableShader(id) { setShader(id).catch((e) => console.warn("[native] shader", id, e)); },
    setAmbient(on) { if (ambient !== !!on) { ambient = !!on; place(); } },
    setVolume(v) { engine.volume(Math.max(0, Math.min(1, v))).catch(() => {}); },
    pause() { paused = true; engine.pause(true).catch(() => {}); },
    play() { paused = false; engine.pause(false).catch(() => {}); },
    checkGamepadInputs() {},
    updateGamepadLabels() {},
    native: true,
  };

  // ---- shaders: the same presets EmulatorJS would run (its own, and ours: window.EJS_shaders),
  // their files sent to the app, which runs them as RetroArch's GL driver does
  const smooth = !!cfg.prefs_video?.smooth;
  let shaderAsk = 0;
  async function setShader(id) {
    const ask = ++shaderAsk;
    if (!id || id === "disabled") return engine.shader(null, null, smooth);
    const all = { ...(await builtinShaders()), ...(window.EJS_shaders || {}) };
    const def = all[id];
    if (!def) throw new Error("unknown shader");
    const text = (v) => new TextEncoder().encode(v);
    const b64 = (v) => Uint8Array.from(atob(v), (c) => c.charCodeAt(0));
    const value = (r) => (r.type === "base64" ? b64(r.value) : text(r.value));
    const preset = typeof def === "string" ? "shaders = 1\nshader0 = shader.glsl\n" : new TextDecoder().decode(value(def.shader));
    const files = {};
    if (typeof def === "string") files["shader.glsl"] = text(def);
    for (const r of def.resources || []) files[r.name] = value(r);
    // lookup pictures the page fetches itself (gbShader.js, crtHyllian.js): from the server's shader folders
    const tex = /^\s*textures\s*=\s*"?([^"\n]*)"?/m.exec(preset);
    for (const name of (tex?.[1] || "").split(";").map((t) => t.trim()).filter(Boolean)) {
      const file = new RegExp(`^\\s*${name}\\s*=\\s*"?([^"\\n]*)"?`, "m").exec(preset)?.[1];
      if (!file || files[file]) continue;
      for (const dir of ["/shaders/gameboy/", "/shaders/crt-hyllian/"]) {
        const r = await fetch(dir + file).catch(() => null);
        // (a missing file comes back as the site's page: only a picture counts)
        if (r?.ok && /^image\//.test(r.headers.get("content-type") || "")) { files[file] = new Uint8Array(await r.arrayBuffer()); break; }
      }
    }
    if (ask !== shaderAsk) return;
    await engine.shader(preset, Object.fromEntries(Object.entries(files).map(([k, v]) => [k, Array.from(v)])), smooth);
  }

  const gm = {
    Module: {},
    FS: { mkdir() {}, writeFile() {}, readFile() { throw new Error("no file system in the app's engine"); }, analyzePath: () => ({ exists: false }) },
    functions: {
      simulateInput: (p, i, v) => gm.simulateInput(p, i, v),
      toggleRewind: (on) => { engine.call(`rewind:${on ? 1 : 0}`).catch(() => {}); },
      saveStateInfo: () => "|1",
    },
    getFrameNum: () => frame,
    getVideoDimensions(what) {
      if (!info) return 0;
      return what === "width" ? info.width : what === "height" ? info.height : info.aspect;
    },
    getCoreOptions() {
      // EmulatorJS's text form: "key|default; value1|value2"
      return (info?.options || []).map((o) => `${o.key}|${o.values[0]}; ${o.values.join("|")}`).join("\n");
    },
    getSaveFilePath: () => `/data/saves/${saveName || (cfg.rom_name || "game").replace(/\.[^.]+$/, "") + ".srm"}`,
    getDiskCount() { if (discs.count < 2) throw new Error("one disc"); return discs.count; },
    getCurrentDisk() { return discs.current; },
    setCurrentDisk(i) {
      discs.current = i;
      engine.call(`disc:${i}`).catch((e) => console.warn("[native] disc", i, e));
    },
    supportsStates: () => true,
    setVariable(k, v) { engine.option(k, String(v)).catch(() => {}); },
    async getState() { return new Uint8Array(await engine.call("serialize")); },
    async loadState(bytes) { await engine.loadState(bytes); },
    async getSaveFile() { return new Uint8Array(await engine.call("sram")); },
    loadSaveFiles() {},
    restart() { engine.call("reset").catch(() => {}); },
    toggleMainLoop(on) { on ? emu.play() : emu.pause(); },
    toggleFastForward(on) { ff = on ? ffRatio : 1; engine.speed(ff).catch(() => {}); },
    setFastForwardRatio(r) { ffRatio = r || 0; if (ff !== 1) engine.speed(ffRatio).catch(() => {}); },
    setRewindGranularity(n) { engine.call(`rewind-granularity:${n | 0 || 2}`).catch(() => {}); },
    simulateInput(p, i, v) {
      if (p < 0 || p > 3) return;
      if (i < 16) touch[p] = v ? touch[p] | (1 << i) : touch[p] & ~(1 << i);
      else if (i < 24) touchAxes[p][(i - 16) >> 1] = (i % 2 === 0 ? 1 : -1) * (v ? 32767 : 0);
    },
    // The picture as 64 x 48 gray, for translation's "has the text held still" check (in the
    // browser it reads the game's canvas; here the engine makes it from its newest frame).
    // Asked for synchronously, so a copy is kept fresh from the first ask on.
    nativeThumb() {
      if (!thumbTimer && !gone) {
        const get = () => engine.call("thumb").then((b) => { const u = new Uint8Array(b); thumbNow = u.length ? u : null; }).catch(() => {});
        get();
        thumbTimer = setInterval(get, 100);
      }
      return thumbNow;
    },
    async screenshot() {
      const raw = new Uint8Array(await engine.screenshot());
      const dv = new DataView(raw.buffer, raw.byteOffset);
      const w = dv.getUint32(0, true), h = dv.getUint32(4, true);
      if (!w || !h) return null;
      const c = document.createElement("canvas");
      c.width = w; c.height = h;
      c.getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(raw.buffer, raw.byteOffset + 8, w * h * 4), w, h), 0, 0);
      const blob = await new Promise((r) => c.toBlob(r, "image/png"));
      return blob ? new Uint8Array(await blob.arrayBuffer()) : null;
    },
  };
  emu.gameManager = gm;
  window.__rcadeNative = emu;   // (the app's automated tests)

  // ---- netplay: the patched core's rcade_* calls (cores/apply_patch.py) for sync.js, kept
  // here and sent to the engine in one batch per display frame (engine/step.rs runs them as
  // the browser's core does: ops in order, then the granted frames)
  const RING_BYTES = 64 * 4 * 24 * 2;
  const MEM_IDS = [0, 1, 0x100, 0x101, 0x210, 0x211, 0x220, 0x221, 0x222, 0x223, 0x300];   // (0x300: the CPC keyboard, sync.js KBD)
  const memSizes = new Map();
  const step = { on: false, ops: [], blobs: [], waiters: [], busy: false, again: false, raf: 0 };
  const mirror = { next: 0, size: 0, snaps: new Set(), hashes: new Map() };
  // what an op does to the frame count and snapshots, right away (as the C does)
  const effect = (op) => {
    if (op[0] === "frame") { mirror.next = op[1]; mirror.snaps.clear(); mirror.hashes.clear(); }
    else if (op[0] === "rollback") mirror.next = op[1];
    else if (op[0] === "mode") { mirror.snaps.clear(); mirror.hashes.clear(); }
  };
  const queue = (op, blobs = []) => {
    // (a load names where its bytes are: after the ring and the bytes queued before it)
    if (op[0] === "load") op.splice(1, 0, step.blobs.reduce((n, b) => n + b.length, 0));
    step.blobs.push(...blobs);
    effect(op);
    step.ops.push(op);
    return step.ops.length - 1;
  };
  // an op with an answer: resolves after its batch
  const ask = (op, blobs) => new Promise((resolve) => {
    const i = queue(op, blobs);
    step.waiters.push([i, resolve]);
    flush();
  });
  async function flush() {
    if (step.busy) { step.again = true; return; }
    if (!step.ops.length && !step.on) return;
    const ops = step.ops, blobs = step.blobs, waiters = step.waiters;
    step.ops = []; step.blobs = []; step.waiters = [];
    // The frames this batch grants count as run from now on, as in the browser, where they run
    // before the page handles anything else: an input that arrives meanwhile for one of them
    // must roll back, not just be rewritten in the ring (which this batch already carries).
    let g = 0;
    for (const op of ops) {
      if (op[0] === "grant") g += op[1];
      else if (op[0] === "rollback" || op[0] === "frame" || op[0] === "mode") g = 0;
    }
    if (step.on) {
      const to = mirror.next + Math.min(g, 32);
      for (let f = mirror.next; f < to; f++) {
        for (const old of mirror.snaps) if (old % 16 === f % 16) mirror.snaps.delete(old);
        mirror.snaps.add(f);
      }
      mirror.next = to;
    }
    const total = blobs.reduce((n, b) => n + b.length, 0);
    const body = new Uint8Array(RING_BYTES + total);
    body.set(M.HEAPU8, 0);
    let at = RING_BYTES;
    for (const b of blobs) { body.set(b, at); at += b.length; }
    step.busy = true;
    let reply = null;
    try { reply = new Uint8Array(await engine.step(ops, body)); }
    catch (e) { console.warn("[native] step", e); }
    step.busy = false;
    if (reply) {
      const n = new DataView(reply.buffer, reply.byteOffset).getUint32(0, true);
      const r = JSON.parse(new TextDecoder().decode(reply.subarray(4, 4 + n)));
      const blobAt = 4 + n;
      mirror.next = r.next; mirror.size = r.size;
      mirror.snaps = new Set(r.snaps);
      mirror.hashes = new Map(r.hashes);
      for (const op of step.ops) effect(op);    // (made while this batch was out)
      for (const [i, resolve] of waiters) {
        const v = r.results[i];
        resolve(Array.isArray(v) ? reply.slice(blobAt + v[0], blobAt + v[0] + v[1]) : v);
      }
    } else for (const [, resolve] of waiters) resolve(null);
    if (step.again || step.waiters.length) { step.again = false; flush(); }
  }
  // each display frame: our controllers, then sync.js's tick, then the batch
  function stepLoop() {
    if (gone || !step.on) return;
    step.raf = requestAnimationFrame(stepLoop);
    if (step.busy) return;
    readPads();
    try { M.rcadeTick?.(); } catch (e) { console.error("[native] tick", e); }
    flush();
  }
  const M = {
    rcadeNative: true,
    HEAPU8: new Uint8Array(RING_BYTES),
    rcadeTick: null,
    _rcade_step_mode(on) {
      step.on = !!on;
      queue(["mode", on ? 1 : 0]);
      // (the page's own presses, touch controls included, now go through sync.js)
      lastSent = ""; stepVals.forEach((v) => v.fill(0)); touch.fill(0); touchAxes.forEach((a) => a.fill(0));
      cancelAnimationFrame(step.raf);
      if (step.on) step.raf = requestAnimationFrame(stepLoop);
      flush();
    },
    _rcade_grant_frames(n) { queue(["grant", n]); },
    _rcade_frame: () => mirror.next,
    _rcade_set_frame(f) { queue(["frame", f]); },
    _rcade_set_reload(on) { queue(["reload", on ? 1 : 0]); flush(); },
    /** lockstep netplay (sync.js): the engine keeps no snapshots, only RAM fingerprints */
    rcadeLockstep(on) { queue(["lockstep", on ? 1 : 0]); flush(); },
    _rcade_input_ptr: () => 0,
    _rcade_serialize_size: () => mirror.size,
    _rcade_rollback(f) {
      if (!mirror.snaps.has(f)) return 0;
      queue(["rollback", f]);
      return 1;
    },
    _rcade_snapshot_ptr: () => 0,          // (here: rcadeHash, rcadeSnapshot)
    /** the fingerprint of the snapshot before frame f (60k+1 only), if there is one */
    rcadeHash: (f) => mirror.hashes.get(f),
    /** the state now, saved and loaded back (sync.js sendState "start") */
    rcadeSaveNow: () => ask(["save"]),
    rcadeSnapshot: (f) => ask(["snap", f]),
    rcadeSram: () => ask(["sram"]),
    /** the host's save RAM (if its size matches ours) and then its state */
    rcadeLoad: (state, sram) => ask(["load", state.length, sram?.length || 0], sram?.length ? [state, sram] : [state]),
    // the core's memory regions by id (the link cable's): sizes known from the start,
    // reads and writes in order with everything else
    _rcade_memory_size: (id) => memSizes.get(id) || 0,
    _rcade_memory_ptr: () => 0,
    rcadeMem: (id) => ask(["mem", id]),
    rcadeMemSet(id, off, bytes) { queue(["memset", id, off, step.blobs.reduce((n, b) => n + b.length, 0), bytes.length], [bytes]); flush(); },
    rcadeReset() { queue(["reset"]); flush(); },
    // what the core calls each pad button (the controller guide's per-game names, which the
    // browser reads from the core's memory): a handle for UTF8ToString, 0 for none. The names
    // come from the engine a moment later; the guide asks again while there are none.
    _rcade_input_desc(port, id) {
      if (Date.now() - descs.at > 900) {
        descs.at = Date.now();
        engine.call("inputdesc").then((b) => { descs.list = JSON.parse(new TextDecoder().decode(b) || "[]"); }).catch(() => {});
      }
      const i = descs.list.findIndex(([p, d]) => p === port && d === id);
      return i < 0 ? 0 : i + 1;
    },
    UTF8ToString: (h) => descs.list[h - 1]?.[2] ?? "",
  };
  const descs = { at: 0, list: [] };
  gm.Module = M;

  // ---- input: the player's mapping, every display frame
  const typing = KEYBOARD_CORES.has(cfg.core) && !!engine.key;
  if (typing) emu.defaultCoreOpts.useKeyboard = true;    // (the player then leaves Space and Backspace to it)
  const keysDown = new Set();                             // (typing) libretro key numbers down
  const onKey = (down) => (e) => {
    if (typing) {
      // the computer's own keys: while the game runs, not while typing in the page's fields
      const code = RETROK[e.code];
      if (!code || (down && (paused || e.target?.closest?.("input, textarea, select, [contenteditable]")))) return;
      if (!down && !keysDown.has(code)) return;
      down ? keysDown.add(code) : keysDown.delete(code);
      const ch = down && e.key.length === 1 ? e.key.codePointAt(0) : 0;
      engine.key(code, down, ch, keyMods(e)).catch(() => {});
      return;
    }
    const n = keyName(e);
    down ? held.add(n) : held.delete(n);
  };
  const kd = onKey(true), ku = onKey(false);
  window.addEventListener("keydown", kd, true);
  window.addEventListener("keyup", ku, true);
  const releaseKeys = () => {
    held.clear();
    for (const code of keysDown) engine.key(code, false, 0, 0).catch(() => {});
    keysDown.clear();
  };
  window.addEventListener("blur", releaseKeys);
  // (the menu pauses the game: a key held then would stay down in the computer)
  const pauseNow = emu.pause;
  emu.pause = () => { releaseKeys(); pauseNow(); };

  const pads = () => Array.from(navigator.getGamepads?.() || []).filter((p) => p && p.connected);
  // (the app's log hears when the controller reads come late or the button hand-off is slow:
  // a player's presses not reaching the game (2026-12-26) is looked into from there)
  const lag = { lastPoll: 0, gaps: 0, gap: 0, slow: 0, worst: 0, hidden: 0, unfocused: 0 };
  function poll() {
    if (gone) return;
    raf = requestAnimationFrame(poll);
    const now = performance.now();
    if (lag.lastPoll && now - lag.lastPoll > 150) {
      lag.gaps++; lag.gap = Math.max(lag.gap, now - lag.lastPoll);
      if (document.hidden) lag.hidden++;
      if (!document.hasFocus()) lag.unfocused++;
    }
    lag.lastPoll = now;
    if (!step.on) readPads();          // (netplay reads them in its own loop, right before its tick)
  }
  const lagTimer = setInterval(() => {
    const now = performance.now();
    if (lag.lastPoll && now - lag.lastPoll > 1000) { lag.gaps++; lag.gap = Math.max(lag.gap, now - lag.lastPoll); }
    if (lag.gaps || lag.slow) {
      engine.note?.(`controller reads: ${lag.gaps} late (longest ${Math.round(lag.gap)} ms; ${lag.hidden} with the page hidden, ${lag.unfocused} unfocused); ` +
        `${lag.slow} slow hand-offs to the game (longest ${Math.round(lag.worst)} ms) in 10 s`).catch?.(() => {});
    }
    Object.assign(lag, { gaps: 0, gap: 0, slow: 0, worst: 0, hidden: 0, unfocused: 0 });
  }, 10000);
  let padsTold = "";
  const padSeen = new Set(), heldSince = [0, 0, 0, 0], heldBits = [0, 0, 0, 0], heldTold = [0, 0, 0, 0];
  const padDesc = (pad) => `${pad.id.slice(0, 60)} (${pad.mapping || "no standard mapping"}): axes [${pad.axes.map((a) => a.toFixed(2)).join(" ")}], down [${pad.buttons.map((b, i) => (b.pressed || b.value > 0.1 ? `${i}=${b.value.toFixed(2)}` : "")).filter(Boolean).join(" ")}]`;
  function readPads() {
    const list = pads();
    // (the log: each controller as the page first sees it, and a button that stays down 3 s,
    // with the sticks then: a trigger or stick that reads as held keeps games from taking presses)
    for (const pad of list) if (!padSeen.has(pad.index)) { padSeen.add(pad.index); engine.note?.(`controller ${pad.index}: ${padDesc(pad)}`).catch?.(() => {}); }
    // (how many the page sees, Xbox ones first: the Windows app plays any it can't see itself)
    const told = `${list.filter((p) => /xinput/i.test(p.id)).length},${list.length}`;
    if (told !== padsTold) { padsTold = told; const [x, a] = told.split(",").map(Number); engine.pads?.(x, a).catch?.(() => {}); }
    const out = [];
    for (let p = 0; p < 4; p++) {
      const pad = list[p];
      const ctl = emu.controls[p] || {};
      let bits = touch[p];
      const axis = [0, 0, 0, 0];             // what indices 16..23 say, as -1..1
      for (let i = 0; i < 24; i++) {
        const c = ctl[i];
        if (!c) continue;
        let v = 0;
        if (pad) for (const l of [c.value2, ...(c.extra || [])]) if (typeof l === "string") v = Math.max(v, readLabel(pad, l));
        if (p === 0 && c.value && held.has(String(c.value).toLowerCase())) v = 1;
        if (i < 16) { if (v > 0.5) bits |= 1 << i; }
        else axis[(i - 16) >> 1] += (i % 2 === 0 ? 1 : -1) * v;
      }
      const a = axis.map((v, k) => Math.max(-32768, Math.min(32767, Math.round(v * 32767) || touchAxes[p][k])));
      out.push([bits, a]);
      const nowT = performance.now();
      if (bits !== heldBits[p]) { heldBits[p] = bits; heldSince[p] = nowT; }
      else if (bits && nowT - heldSince[p] > 3000 && nowT - heldTold[p] > 30000) {
        heldTold[p] = nowT;
        engine.note?.(`player ${p + 1} has held buttons ${bits.toString(2).padStart(16, "0")} (RetroPad bits, 0 = B at the right) for 3 s${pad ? "; " + padDesc(pad) : ""}`).catch?.(() => {});
      }
    }
    if (step.on) {
      // netplay: our controllers go to sync.js (which wraps simulateInput), as EmulatorJS's
      // gamepad code hands them over in the browser: buttons 1/0, each stick direction 0..32767
      out.forEach(([bits, a], p) => {
        const v = stepVals[p];
        for (let i = 0; i < 24; i++) {
          const want = i < 16 ? (bits >> i) & 1 : Math.min(32767, Math.max(0, (i % 2 === 0 ? 1 : -1) * a[(i - 16) >> 1]));
          if (want !== v[i]) { v[i] = want; gm.simulateInput(p, i, want); }
        }
      });
      return;
    }
    const key = JSON.stringify(out);
    if (key === lastSent) return;
    lastSent = key;
    const t0 = performance.now();
    out.forEach(([bits, a], port) => engine.input(port, bits, a).then(() => {
      const dt = performance.now() - t0;
      if (dt > 50) { lag.slow++; lag.worst = Math.max(lag.worst, dt); }
    }, () => {}));
  }

  // ---- where the game goes: the game element's place, in device pixels
  // (and the glow beside the picture, which the app draws there: the player says when)
  let lastRect = "", ambient = false;
  function place() {
    if (gone || !host) return;
    let r = host.getBoundingClientRect();
    let x = r.left, y = r.top;
    // the page may sit in the site's frame (PlayerHost): add the frame's place
    try {
      const fe = window.frameElement;
      if (fe) { const fr = fe.getBoundingClientRect(); x += fr.left; y += fr.top; }
    } catch {}
    const d = window.devicePixelRatio || 1;
    const rect = [x * d, y * d, r.width * d, r.height * d].map((v) => Math.round(v));
    const k = rect.join(",") + (ambient ? "+glow" : "");
    if (k !== lastRect && r.width > 0) { lastRect = k; engine.layout(rect, ambient).catch(() => {}); }
  }
  const ro = new ResizeObserver(place);
  if (host) ro.observe(host);
  const placeTimer = setInterval(place, 250);
  const statusTimer = setInterval(async () => {
    try {
      const s = await engine.status();
      frame = s.frames;
      info = { ...info, ...s };
      if (!s.running && !gone) { stop(); hooks.exit?.(); }
    } catch {}
  }, 500);

  function stop() {
    if (gone) return;
    gone = true;
    cancelAnimationFrame(raf);
    clearInterval(lagTimer);
    clearInterval(placeTimer);
    clearInterval(statusTimer);
    clearInterval(thumbTimer);
    ro.disconnect();
    window.removeEventListener("keydown", kd, true);
    window.removeEventListener("keyup", ku, true);
    window.removeEventListener("blur", releaseKeys);
    document.documentElement.classList.remove("native-play");
    window.parent?.postMessage?.({ type: "rcade:native-layer", on: false }, location.origin);
  }
  emu.exit = async () => { stop(); await engine.stop().catch(() => {}); };
  window.addEventListener("pagehide", () => { engine.stop().catch(() => {}); stop(); });

  try {
    info = await engine.start({
      gameId: cfg.game.id,
      options: Object.fromEntries(Object.entries(options || {}).filter(([k]) => !/^(rewindEnabled|save-state-|webgl2|fps)/.test(k)).map(([k, v]) => [k, String(v)])),
      save: saveBytes?.length ? Array.from(saveBytes) : null,
      saveName,
      rewind: options?.rewindEnabled === "enabled",
      netplay: !!netplay,
      onlineSave: !!onlineSave,   // (lockstep: the host's save, in a folder of its own)
      // LAN Play: the console's wireless through the server, as this player (adhoc.rs)
      ...(adhoc ? { adhocLobby: adhoc.lobby, adhocName: adhoc.name } : {}),
      // a link cable: the player's game in the first machine, the other's in the second
      ...(linkGames?.length === 2 ? { gameId: linkGames[0], linkGame: linkGames[1] } : {}),
    });
  } catch (e) {
    stop();
    hooks.error?.(String(e?.message || e));
    throw new Error(`The app couldn't start this game: ${e?.message || e}`);
  }
  emu.started = true;
  // the core's memory regions the player reads and writes directly: a cartridge's clock (1),
  // the link cable's (their sizes don't change while it runs)
  {
    const r = await ask(["msizes", ...MEM_IDS]);
    if (Array.isArray(r?.sizes)) MEM_IDS.forEach((id, i) => memSizes.set(id, r.sizes[i]));
  }
  // the discs of a multi-disc game (its .m3u): how many, and which is in
  try {
    const d = new DataView(new Uint8Array(await engine.call("discs")).buffer);
    discs = { count: d.getUint32(0, true), current: d.getUint32(4, true) };
  } catch {}
  emu.setVolume(volume);
  if (smooth) setShader("disabled").catch(() => {});   // (the player names a shader itself, if there is one)
  place();
  poll();
  // (after the caller has the object, like EmulatorJS's own start event)
  setTimeout(() => hooks.start?.(), 0);
  return emu;
}
