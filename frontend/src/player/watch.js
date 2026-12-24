// Spectating with input sync. The spectator's browser runs the same game; the
// player (or, in a multiplayer game, the lobby host) sends its state once and
// then every frame's confirmed inputs. No video travels, so watching works on
// slow connections, and the picture and sound are full quality.
//
// The spectator only ever plays confirmed frames, so there is nothing to
// predict or roll back: it runs a few frames behind the players.

import { addIce, remoteSet } from "./iceQueue.js";
import { signaling } from "./netplay.js";

const ICE = [{ urls: "stun:stun.l.google.com:19302" }, { urls: "stun:stun1.l.google.com:19302" }];
const KEYS = 24;
const RING = 64;
const REC = 18;
const FRAME_BYTES = 4 * REC;
const BUFFER = 3;          // frames kept in hand to ride out network jitter

/**
 * @param o.gm        EmulatorJS game manager (patched core loaded)
 * @param o.sourceId  user id that sends the game (player, or lobby host)
 * @param o.name      our name, shown to the player
 * @param o.fps       the system's frame rate
 * @param o.setOptions  apply the player's core options
 * @param o.onStatus  ({phase: "connecting"|"running"|"ended", behind})
 */
export function watchSession(o) {
  const { gm, sourceId } = o;
  const M = gm.Module;
  if (typeof M._rcade_step_mode !== "function") throw new Error("old-core");
  const frameMs = 1000 / (o.fps || 60);
  const iceServers = o.ice?.length ? o.ice : ICE;

  gm.simulateInput = () => {};       // spectators have no controls
  M._rcade_step_mode(1);              // frozen until the player's state arrives

  const frames = new Map();           // frame -> Int16Array(4 * KEYS)
  let have = -1;                      // newest frame with inputs and all before it
  let L = 0, running = false, credit = 0, lastT = 0, phase = "connecting";
  let pc = null, sid = null, incoming = null, ended = false, lostTimer = 0;

  // ---- inputs
  function onInputs(buf) {
    const d = new DataView(buf);
    if (d.getUint8(0) !== 2) return;
    const first = d.getUint32(1, true), n = d.getUint16(5, true);
    for (let i = 0; i < n; i++) {
      const f = first + i;
      if (f < L || frames.has(f)) continue;
      const rec = new Int16Array(4 * KEYS);
      for (let s = 0; s < 4; s++) {
        const off = 7 + i * FRAME_BYTES + s * REC, mask = d.getUint16(off, true);
        for (let k = 0; k < 16; k++) rec[s * KEYS + k] = (mask >> k) & 1;
        for (let k = 0; k < 8; k++) rec[s * KEYS + 16 + k] = d.getInt16(off + 2 + k * 2, true);
      }
      frames.set(f, rec);
    }
    while (frames.has(have + 1)) have++;
  }

  // ---- the frame loop: play confirmed frames at the game's own pace
  function tick() {
    if (!running) return;
    const now = performance.now();
    credit = Math.min(credit + (now - lastT) / frameMs, 8);
    lastT = now;
    const avail = have - L + 1;
    if (avail <= 0) { credit = Math.min(credit, 1); return; }
    if (avail > BUFFER + 20) credit += 1;           // fell behind (or the player fast-forwards): catch up
    let n = Math.min(Math.floor(credit), avail, 6);
    if (avail <= BUFFER && n > 1) n = 1;
    if (n <= 0) return;
    const heap = new Int16Array(M.HEAPU8.buffer);
    const base = M._rcade_input_ptr() >> 1;
    for (let i = 0; i < n; i++) {
      const f = L + i;
      heap.set(frames.get(f), base + (f % RING) * 4 * KEYS);
      frames.delete(f);
    }
    M._rcade_grant_frames(n);
    L += n;
    credit -= n;
  }
  // testing aid: what the spectator has in hand
  let lastHook = 0, raf = 0;
  M.rcadeTick = () => { lastHook = performance.now(); tick(); };
  const fallback = () => { raf = requestAnimationFrame(fallback); if (performance.now() - lastHook > 100) tick(); };
  raf = requestAnimationFrame(fallback);

  // ---- state from the player
  function applyState(m, bytes) {
    o.setOptions?.(m.options || {});
    if (M.rcadeNative) {
      // the desktop app's engine: queued in order with the frame count and the grants that follow
      M.rcadeLoad(bytes, null).then((ok) => { if (!ok) console.warn("[watch] state did not load"); });
    } else {
      const ptr = M._malloc(bytes.length);
      M.HEAPU8.set(bytes, ptr);
      M._rcade_unserialize(ptr, bytes.length);
      M._free(ptr);
    }
    M._rcade_set_frame(m.frame);
    L = m.frame;
    for (const k of [...frames.keys()]) if (k < L) frames.delete(k);
    have = L - 1;
    while (frames.has(have + 1)) have++;
    credit = 0; lastT = performance.now();
    running = true;
    setPhase("running");
  }

  function onCtl(raw) {
    if (raw instanceof ArrayBuffer) {
      if (!incoming) return;
      incoming.parts.push(new Uint8Array(raw));
      incoming.got += raw.byteLength;
      if (incoming.got >= incoming.m.size) {
        const bytes = new Uint8Array(incoming.m.size);
        let off = 0; for (const p of incoming.parts) { bytes.set(p, off); off += p.length; }
        const m = incoming.m; incoming = null;
        applyState(m, bytes);
      }
      return;
    }
    const m = JSON.parse(raw);
    if (m.t === "state") incoming = { m, parts: [], got: 0 };
  }

  function setPhase(p) {
    phase = p;
    o.onStatus?.({ phase });
  }

  // ---- connection to the player
  const sig = signaling(null, async (from, data) => {
    if (from !== sourceId) return;
    if (data.offer) {
      pc?.close();
      pc = new RTCPeerConnection({ iceServers });
      sid = data.sid;
      const mine = pc;
      const ch = {};
      pc.ondatachannel = (e) => {
        const c = e.channel;
        c.binaryType = "arraybuffer";
        if (c.label === "in") { ch.inp = c; c.onmessage = (ev) => onInputs(ev.data); }
        else { ch.ctl = c; c.onmessage = (ev) => onCtl(ev.data); c.onopen = () => c.send(JSON.stringify({ t: "watch-ready" })); }
      };
      pc.onicecandidate = (e) => e.candidate && sig.signal(sourceId, { candidate: e.candidate, sid });
      pc.onconnectionstatechange = () => {
        if (pc !== mine) return;
        clearTimeout(lostTimer);
        if (["disconnected", "failed", "closed"].includes(pc.connectionState) && running) {
          // the player's page went away without saying goodbye (closed tab, crash)
          lostTimer = setTimeout(() => { if (pc === mine && pc.connectionState !== "connected") { ended = true; setPhase("ended"); } }, 6000);
        }
      };
      await pc.setRemoteDescription(data.offer);
      await remoteSet(pc);
      await pc.setLocalDescription(await pc.createAnswer());
      sig.signal(sourceId, { answer: pc.localDescription, sid });
      stopKnock();
    } else if (data.sid && data.sid !== sid) {
      return;
    } else if (data.candidate) {
      await addIce(pc, data.candidate);
    } else if (data.bye) {
      ended = true;
      setPhase("ended");
    }
  });

  let knockTimer = 0;
  function knock() {
    stopKnock();
    const k = () => sig.signal(sourceId, { hello: true, watch: true, name: o.name || "" });
    k(); knockTimer = setInterval(k, 2000);
  }
  function stopKnock() { clearInterval(knockTimer); }
  knock();
  setPhase("connecting");

  const api = {
    stats: () => ({ phase, frame: L, buffered: Math.max(0, have - L + 1) }),
    end() {
      running = false;
      cancelAnimationFrame(raf);
      M.rcadeTick = null;
      stopKnock();
      if (!ended) sig.signal(sourceId, { bye: true });
      try { pc?.close(); } catch {}
      setTimeout(() => sig.close(), 300);
    },
  };
  api.debug = () => ({ L, have, avail: have - L + 1, queued: frames.size, running, credit: Math.round(credit * 10) / 10 });   // testing aid
  window.__rcadeWatch = api;
  return api;
}
