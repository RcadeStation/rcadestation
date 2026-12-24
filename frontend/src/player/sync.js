// Input-sync netplay with rollback.
//
// Every player runs the game in their own browser; only controller inputs
// travel. The patched core (cores/apply_patch.py) runs in "step mode": it only
// advances when we grant frames, applies each frame's inputs from a ring we
// write, and keeps a snapshot before every frame so we can rewind.
//
//  * Local input takes effect DELAY frames later, which hides most of the
//    network delay. Inputs we don't have yet are predicted (the player keeps
//    holding what they held); when the real input differs, we roll back to that
//    frame and re-run the frames in between, all within one screen refresh.
//  * Star topology: guests connect to the host, the host relays inputs.
//  * The host's game state is the reference: it is sent at the start, and
//    again whenever the regular state fingerprints stop matching.
//
// Lockstep (o.lockstep: the desktop app's Dreamcast, GameCube, Wii and PS2, whose
// states are far too big to keep one before every frame): no guessing and no
// rollback. A frame runs only once everyone's input for it is in, so the delay
// covers the whole trip (about half the ping, plus a frame), and the engine keeps
// no snapshots (engine/step.rs): it fingerprints the system RAM, and saves a state
// there and then for a resync or a spectator.

import { addIce, remoteSet } from "./iceQueue.js";
import { signaling } from "./netplay.js";

const ICE = [{ urls: "stun:stun.l.google.com:19302" }, { urls: "stun:stun1.l.google.com:19302" }];
const KEYS = 24;
const RING = 64;          // frames in the core's input ring
const REPLAY_STEP = 30;   // frames re-run per refresh after a repair: under RING/2 (and the app engine's 32 a batch)
const SNAPS = 16;         // snapshots the core keeps
const MAXPRED = 12;       // furthest we run ahead of a player's confirmed input
const HIST = 1024;        // confirmed-input history per player (frames)
const SEND_WINDOW = 16;   // each packet repeats this many recent frames
const REC = 18;           // bytes per input record: 16 buttons bitmask + 8 axes
const CHUNK = 16000;
const RESENT = 0xffffffff; // sender frame of inputs sent again on request: says nothing about where anyone is

// ------------------------------------------------------------------ wire format
function packInputs(slot, senderFrame, first, records) {
  const buf = new ArrayBuffer(10 + records.length * REC);
  const d = new DataView(buf);
  d.setUint8(0, 1); d.setUint8(1, slot);
  d.setUint32(2, senderFrame, true); d.setUint32(6, first, true);
  records.forEach((r, i) => {
    let mask = 0;
    for (let k = 0; k < 16; k++) if (r[k]) mask |= 1 << k;
    const o = 10 + i * REC;
    d.setUint16(o, mask, true);
    for (let k = 0; k < 8; k++) d.setInt16(o + 2 + k * 2, r[16 + k], true);
  });
  return buf;
}

function unpackInputs(buf) {
  const d = new DataView(buf);
  if (d.getUint8(0) !== 1) return null;
  const n = (buf.byteLength - 10) / REC;
  const out = { slot: d.getUint8(1), senderFrame: d.getUint32(2, true), first: d.getUint32(6, true), records: [] };
  for (let i = 0; i < n; i++) {
    const o = 10 + i * REC, r = new Int16Array(KEYS), mask = d.getUint16(o, true);
    for (let k = 0; k < 16; k++) r[k] = (mask >> k) & 1;
    for (let k = 0; k < 8; k++) r[16 + k] = d.getInt16(o + 2 + k * 2, true);
    out.records.push(r);
  }
  return out;
}

const same = (a, b) => { for (let k = 0; k < KEYS; k++) if (a[k] !== b[k]) return false; return true; };

function fnv(bytes) {
  let h = 2166136261;
  for (let i = 0; i < bytes.length; i++) h = Math.imul(h ^ bytes[i], 16777619);
  return h >>> 0;
}

/** Fingerprint of a saved state in the core's memory. Big states (N64: 8 MB)
 * are hashed a 32-bit word at a time, 4x faster than byte by byte, so the
 * check once a second doesn't drop a frame. Smaller states keep the byte
 * hash, so their fingerprints are unchanged. */
const BIG_STATE = 6 << 20;
const ZIP_MIN = 2 << 20;        // states this big are sent deflated (see sendState)

/** Deflate or inflate bytes with the browser's own (de)compression streams. */
async function squeeze(bytes, kind) {
  const stream = new Blob([bytes]).stream().pipeThrough(new globalThis[kind]("deflate-raw"));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}
function stateHash(M, p, n) {
  if (n < BIG_STATE || p & 3) return fnv(M.HEAPU8.subarray(p, p + n));
  const w = new Uint32Array(M.HEAPU8.buffer, p, n >> 2);
  let h = 2166136261;
  for (let i = 0; i < w.length; i++) h = Math.imul(h ^ w[i], 16777619);
  for (let i = n & ~3; i < n; i++) h = Math.imul(h ^ M.HEAPU8[p + i], 16777619);
  return h >>> 0;
}

// ------------------------------------------------------------------ session
/**
 * @param o.gm        EmulatorJS game manager (patched core loaded)
 * @param o.isHost    true for the lobby host
 * @param o.hostId    host's user id (guests connect to it)
 * @param o.mySlot    our player slot (0 = P1)
 * @param o.slots     every player's slot in this game
 * @param o.fps       the system's frame rate
 * @param o.getOptions / o.setOptions  core options (host's win, so all match)
 * @param o.onStatus  ({phase, waitingFor, ...}) for the overlay
 * @param o.cart      link cable: { sram, rtc }, the save we bring (guests hand theirs to the host)
 * @param o.loadCarts (Map slot -> cart) host, right before the start: put the saves into the machines
 * @param o.onSettled (frame, ptr) about once a second: a frame everyone confirmed, and its state in memory
 * @param o.solo      single-player game broadcasting to spectators: every local
 *                    pad keeps its own player slot, nobody else plays
 * @param o.sig       an existing signaling connection to reuse
 * @param o.onSpectators (names) whenever the set of spectators changes
 */
/** Sound in step mode. RetroArch writes it without waiting (a wait would
 *  suspend the core mid-frame), so when a refresh comes late the queue can
 *  run dry. Emscripten's OpenAL then restarts a stopped source from the start
 *  of its queue, which still holds the blocks already played (RetroArch only
 *  clears them out when it needs one): every dry spell replayed up to 60 ms of
 *  old sound, and restarting as soon as one 5 ms block was in left no cushion
 *  for the next late refresh. Now a stopped source picks up after what it
 *  played, and only once a cushion is queued. (Measured with refreshes up to
 *  8 ms late: 85 dry spells in 20 s, each replaying old blocks, before.) */
const CUSHION = 0.08;   // seconds of sound queued before playing again (the buffer holds 160 ms: ejs.js)
function audioCushion(M, on) {
  const AL = M?.AL;
  if (!AL || typeof AL.setSourceState !== "function") return;
  if (!AL.__rcadePlay) {
    const play = AL.setSourceState;
    AL.__rcadePlay = play;
    AL.setSourceState = function (src, state) {
      // 0x1012 AL_PLAYING, 0x1014 AL_STOPPED, 0x1011 AL_INITIAL
      if (AL.__rcadeCushion && state === 0x1012 && (src.state === 0x1014 || src.state === 0x1011)) {
        let ahead = 0;
        for (let i = src.bufsProcessed; i < src.bufQueue.length; i++) {
          const b = src.bufQueue[i];
          if (b && b.frequency) ahead += b.length / b.frequency;
        }
        if (ahead < CUSHION) return;              // stay quiet: RetroArch asks again with the next block
        src.state = 0x1011; src.bufOffset = 0;    // play on from bufsProcessed, not the queue's start
      }
      return play.call(this, src, state);
    };
  }
  AL.__rcadeCushion = on;
}

export function syncSession(o) {
  const { gm, hostId, lobbyId, name } = o;
  const solo = !!o.solo;
  const isHost = solo || o.isHost;
  const mySlot = solo ? 0 : o.mySlot;
  const M = gm.Module;
  if (typeof M._rcade_step_mode !== "function" || typeof M._rcade_snapshot_ptr !== "function") {
    // a stock (or outdated) core: it can't run in step with the others
    throw new Error("old-core");
  }
  const iceServers = o.ice?.length ? o.ice : ICE;
  const fps = o.fps || 60;
  const frameMs = 1000 / fps;
  const lockstep = !!o.lockstep && !solo;
  let DELAY = solo ? 0 : 2;
  const maxPred = lockstep ? 0 : MAXPRED;
  let speed = 1;                 // fast forward (solo games only)

  // ---- input bookkeeping
  const conf = new Map();        // slot -> {data: Int16Array(HIST*KEYS), frame: Int32Array(HIST), known}
  const used = new Map();        // slot -> {data: Int16Array(RING*KEYS), frame: Int32Array(RING)}
  const dropped = new Map();     // slot -> first frame after the player left (inputs are 0 from then)
  const lastSeen = new Map();    // slot -> {senderFrame, at}
  let slots = solo ? [0, 1, 2, 3] : [...new Set([...(o.slots || []), mySlot])].sort();
  const localSlots = solo ? [0, 1, 2, 3] : [mySlot];
  const local = new Int16Array(KEYS);
  const ZERO = new Int16Array(KEYS);

  function track(slot) {
    if (conf.has(slot)) return;
    const c = { data: new Int16Array(HIST * KEYS), frame: new Int32Array(HIST).fill(-1), known: -1 };
    conf.set(slot, c);
    used.set(slot, { data: new Int16Array(RING * KEYS), frame: new Int32Array(RING).fill(-1) });
    for (let f = 0; f < DELAY; f++) store(slot, f, ZERO);   // nobody presses anything before the delay
  }

  function getConf(slot, f) {
    const d = dropped.get(slot);
    if (d !== undefined && f >= d) return ZERO;
    const c = conf.get(slot), i = f % HIST;
    return c && c.frame[i] === f ? c.data.subarray(i * KEYS, i * KEYS + KEYS) : null;
  }

  function known(slot) {
    if (dropped.has(slot)) return Infinity;
    return conf.get(slot)?.known ?? -1;
  }

  /** Record a confirmed input; returns true if it was new. */
  function store(slot, f, rec) {
    const c = conf.get(slot);
    if (!c || f <= c.known - HIST + 8) return false;
    const i = f % HIST;
    if (c.frame[i] === f) return false;
    c.frame[i] = f;
    c.data.set(rec, i * KEYS);
    while (c.frame[(c.known + 1) % HIST] === c.known + 1) c.known++;
    return true;
  }

  // ---- simulation state
  let L = 0;                     // frames written and granted so far (logical frame)
  let rollbackTo = null;
  let t0 = 0, running = false, phase = "connecting";
  let raf = 0;
  const stats = { rollbacks: 0, rolledFrames: 0, stalls: 0, resyncs: 0, rtt: null, advantage: 0 };
  let advAcc = 0, advN = 0;
  const hashes = new Map();      // frame -> our hash (host also keeps guests' reports)
  let stalledSince = 0;
  let replay = null;             // {from, to}: frames still to re-run after a repair (tick, 1b)

  const I16 = () => new Int16Array(M.HEAPU8.buffer);

  /** Write the inputs for frame f into the core's ring (confirmed or predicted). */
  function writeInputs(f) {
    const base = (M._rcade_input_ptr() >> 1) + (f % RING) * 4 * KEYS;
    const heap = I16();
    for (let s = 0; s < 4; s++) {
      let rec = ZERO;
      if (slots.includes(s)) {
        rec = getConf(s, f);
        if (!rec) {                       // predict: keep holding what they held last
          const k = known(s);
          rec = (k >= 0 && getConf(s, k)) || ZERO;
        }
        const u = used.get(s);
        if (u) { u.frame[f % RING] = f; u.data.set(rec, (f % RING) * KEYS); }
      }
      heap.set(rec, base + s * KEYS);
    }
    if (window.__rcadeSyncTrace) {      // testing aid: what each frame finally ran with
      const t = (window.__rcadeSyncTraceLog ||= new Map());
      t.set(f, [0, 1, 2, 3].map((s) => Array.from(heap.subarray(base + s * KEYS, base + s * KEYS + 16)).join("")).join("|"));
    }
  }

  /** A confirmed input arrived for (slot, f): fix up anything that used a wrong guess. */
  function check(slot, f) {
    if (f >= L) return;                        // not simulated yet: will be written fresh
    if (replay && f >= replay.from) return;    // (re-run after a repair, in a later piece: written then)
    const u = used.get(slot);
    const rec = getConf(slot, f);
    if (!u || !rec) return;
    if (u.frame[f % RING] === f && same(u.data.subarray((f % RING) * KEYS, (f % RING) * KEYS + KEYS), rec)) return;
    if (f >= M._rcade_frame()) { writeInputs(f); return; }   // granted but not run yet: just rewrite
    rollbackTo = rollbackTo === null ? f : Math.min(rollbackTo, f);
  }

  let lastLocal = DELAY - 1;     // newest frame our own input is decided for
  function sampleLocal() {
    // our input for frame L+DELAY, sent to everyone. When the delay grows,
    // the frames in between repeat the current input so there is no gap;
    // when it shrinks, already-decided frames stay as they were.
    const f = L + DELAY;
    if (kbd) readKbd(solo ? localBy[0] : local);
    for (let g = lastLocal + 1; g <= f; g++) {
      if (solo) for (const s of localSlots) store(s, g, localBy[s]);
      else store(mySlot, g, local);
    }
    lastLocal = Math.max(lastLocal, f);
    if (solo) return;                     // nobody else plays: spectators get their own feed
    const first = Math.max(0, lastLocal - SEND_WINDOW + 1);
    const recs = [];
    for (let g = first; g <= lastLocal; g++) recs.push(getConf(mySlot, g) || ZERO);
    // (L + 1: this frame is granted right after, and the others compare our count
    // with theirs once their own frame is granted. Sending L made every player
    // look a frame ahead to every other, so both waited a frame each second:
    // 58.7 frames a second instead of 59.7, and a gap in the sound every second.)
    broadcastInputs(packInputs(mySlot, L + 1, first, recs));
  }

  /** Input delay from the measured ping: on a LAN none at all (rollback hides
   *  the rest); over the internet about half the round trip, in frames. */
  function adaptDelay() {
    if (stats.rtt == null || !running || solo) return;
    // (lockstep: nothing hides a late input, so the delay is the whole one-way trip and a frame
    // to spare, however short the ping)
    // (8 ms of it for the machines' own unevenness: at 1 frame on a LAN two apps stalled
    // ~12 times a second waiting for each other, 2026-12-23)
    const want = lockstep ? Math.min(8, Math.ceil((stats.rtt / 2 + 8) / frameMs) + 1)
      : stats.rtt <= 10 ? 0 : Math.min(4, Math.ceil(stats.rtt / 2 / frameMs));
    if (want !== DELAY) DELAY = want;
  }

  function onInputs(p, viaHost) {
    if (p.slot === mySlot || !conf.has(p.slot)) return;
    if (p.senderFrame !== RESENT) lastSeen.set(p.slot, { senderFrame: p.senderFrame, at: performance.now() });
    p.records.forEach((r, i) => { if (store(p.slot, p.first + i, r)) check(p.slot, p.first + i); });
  }

  // ---- the frame loop
  // The patched core calls Module.rcadeTick at the top of every emulator loop
  // pass, right before it runs the frames we grant, so input read here shows
  // up in this same refresh. The animation-frame loop is only a fallback.
  let lastHook = 0;
  M.rcadeTick = () => { lastHook = performance.now(); tick(); };
  function fallbackLoop() {
    raf = requestAnimationFrame(fallbackLoop);
    // (not with the app's engine: its loop ticks whenever it can take a batch, and a tick while
    // a batch is out wrote inputs into the ring that batch's frames were still to read)
    if (!M.rcadeNative && performance.now() - lastHook > 100) tick();
  }

  function tick() {
    if (!running) return;
    try { gm.EJS?.gamepad?.updateGamepadState?.(); } catch {}   // freshest controller state
    const now = performance.now();

    // 1. rewind and re-run frames that used a wrong guess
    if (rollbackTo !== null) {
      const from = rollbackTo; rollbackTo = null;
      const ran = M._rcade_frame();
      if (from < ran) {
        const rb = M._rcade_rollback(from);
        if (rb === -1) {
          rollbackTo = from;                 // core is mid-frame: try again next refresh
        } else if (rb) {
          replay = { from, to: L };          // (1b, right below)
          stats.rollbacks++; stats.rolledFrames += ran - from;
          if (window.__rcadeSyncTrace) (window.__rcadeSyncRbLog ||= []).push([from, ran, L]);
        } else {
          requestResync("rollback too far");
        }
      }
    }

    // 1b. after a repair: re-run up to where we were, a piece at a time. The core reads its
    // inputs from a ring of RING frames, sent whole with each batch; a lockstep state took
    // seconds to come (PS2 50 MB), and one replay of 200+ frames wrote the ring round three
    // times, so all but its last frames ran on later frames' inputs, a drift, repaired, again.
    if (replay && M._rcade_frame() >= replay.from) {   // (the last piece granted first)
      const end = Math.min(replay.to, replay.from + REPLAY_STEP);
      for (let f = replay.from; f < end; f++) writeInputs(f);
      M._rcade_grant_frames(end - replay.from);
      replay.from = end;
      if (end >= replay.to) replay = null;
    }

    // 2. advance to where the clock says we should be
    let want = Math.floor(((now - t0) * speed) / frameMs);
    if (want - L > 8 * speed) { t0 = now - ((L + 2) * frameMs) / speed; want = L + 2; }   // after a stall: don't sprint
    let stalledOn = null;
    for (let n = 0; n < Math.ceil(speed) + 1 && L < want; n++) {
      if (window.__rcadeSyncHalt && L >= window.__rcadeSyncHalt) break;   // testing aid
      if (replay) break;                       // (grants are counts: the re-run's come first, 1b)
      if (L - M._rcade_frame() > 4 + speed) break;                       // core not keeping up (paused?)
      const behind = slots.filter((s) => !localSlots.includes(s) && L - known(s) > maxPred);
      if (behind.length) { stalledOn = behind; break; }
      sampleLocal();
      writeInputs(L);
      M._rcade_grant_frames(1);
      L++;
    }
    if (stalledOn) {
      if (!stalledSince) { stalledSince = now; stats.stalls++; }
      else if (now - stalledSince > 400) { askForInputs(stalledOn); stalledSince = now - 200; }
    } else stalledSince = 0;

    // 3. stay level with the others: if we're ahead, wait a frame now and then
    for (const s of slots) {
      const seen = lastSeen.get(s);
      if (s === mySlot || !seen) continue;
      const theirs = seen.senderFrame + (now - seen.at) / frameMs + (stats.rtt ? stats.rtt / 2 / frameMs : 0);
      advAcc += L - theirs; advN++;
    }
    if (advN >= 60) {
      stats.advantage = advAcc / advN;
      // (lockstep has no guesses to cover a lead: most of a frame ahead stalls on the other's input
      // now and then, twice a second for a host 0.85 ahead after a PS2 repair, 2026-12-23)
      if (stats.advantage > (lockstep ? 0.5 : 1)) t0 += frameMs * Math.min(2, Math.floor(stats.advantage / 2) || 1);
      advAcc = 0; advN = 0;
    }

    // 4. fingerprints of confirmed frames, to catch a desync
    if (!solo) fingerprint();
    feedSpectators();
    report(stalledOn);
  }

  let traceNext = 1;
  function traceStates() {              // testing aid: fingerprint of every confirmed frame
    const ran = M._rcade_frame();
    const minKnown = Math.min(...slots.map(known));
    const t = (window.__rcadeSyncStateLog ||= new Map());
    traceNext = Math.max(traceNext, ran - SNAPS + 2);
    for (; traceNext <= Math.min(minKnown, ran - 2); traceNext++) {
      const p = M._rcade_snapshot_ptr(traceNext + 1);
      if (!p) continue;
      t.set(traceNext, stateHash(M, p, M._rcade_serialize_size()));
    }
  }

  function fingerprint() {
    if (window.__rcadeSyncTrace && rollbackTo === null && !M.rcadeNative) traceStates();
    const ran = M._rcade_frame();
    const minKnown = Math.min(...slots.map(known));
    // newest multiple of 60 that is confirmed for everyone and whose snapshot exists
    // only frames that have settled: confirmed a few frames ago and long since run
    let c = Math.floor(Math.min(minKnown - 4, ran - 8) / 60) * 60;
    // (lockstep's engine keeps its fingerprints, not snapshots: the last 40 of them)
    if (c <= 0 || hashes.has(c) || rollbackTo !== null || (!lockstep && c + 1 < ran - SNAPS + 2)) return;
    let p = 0, h;
    if (M.rcadeHash) {                  // the app's engine hashes these snapshots itself
      h = M.rcadeHash(c + 1);
      if (h === undefined) return;
    } else {
      p = M._rcade_snapshot_ptr(c + 1);
      if (!p) return;
      h = stateHash(M, p, M._rcade_serialize_size());
    }
    hashes.set(c, h);
    o.onSettled?.(c, p);
    for (const k of hashes.keys()) if (k < c - 600) hashes.delete(k);
    if (isHost) compareHashes(c);
    else sendCtl({ t: "hash", f: c, h });
  }

  // ---- status
  let lastReport = 0;
  function report(stalledOn) {
    const now = performance.now();
    if (now - lastReport < 250 && !stalledOn) return;
    lastReport = now;
    o.onStatus?.({
      phase, frame: L, delay: DELAY, waitingFor: stalledOn, rollbacks: stats.rollbacks, rolledFrames: stats.rolledFrames,
      stalls: stats.stalls, resyncs: stats.resyncs, rtt: stats.rtt, advantage: Math.round(stats.advantage * 10) / 10,
      players: slots.length,
    });
  }

  // ---- local controller: capture instead of applying directly
  // Every pad and the keyboard on this machine drive our seat: EmulatorJS hands
  // pads to its players in the order the browser lists them, so a phantom
  // device (a wireless receiver, a virtual pad) can push the real one to
  // "player 2" locally.
  const localBy = [0, 1, 2, 3].map(() => new Int16Array(KEYS));
  // Computers whose keyboard the game reads (Amstrad CPC: cores/patches/cap32.py
  // part 2): in sync mode the core only notes which of its keys this player
  // holds, 16 bytes in the computer's own key-matrix layout, and our record
  // carries them in place of the eight axis words (the core reads no axes).
  // Every machine presses the keys of every player from the frame's inputs.
  // (in the desktop app the struct is in the engine: written and read through it, the keys a
  // frame or so after the core noted them, which the delay before inputs count covers)
  const KBD = 0x300;
  const kbdNative = !!M.rcadeNative && M._rcade_memory_size?.(KBD) === 20;
  const kbd = kbdNative ? 1 : M._rcade_memory_size?.(KBD) === 20 ? M._rcade_memory_ptr(KBD) : 0;
  let kbdLocal = new Uint8Array(16), kbdAsking = false;
  if (kbdNative) M.rcadeMemSet(KBD, 0, new Uint8Array([1, 0, 0, 0, ...new Uint8Array(16)]));
  else if (kbd) { M.HEAP32[kbd >> 2] = 1; M.HEAPU8.fill(0, kbd + 4, kbd + 20); }
  function readKbd(rec) {
    if (kbdNative) {
      if (!kbdAsking) {
        kbdAsking = true;
        M.rcadeMem(KBD).then((b) => { if (b?.length >= 20) kbdLocal = b.slice(4, 20); }).finally(() => { kbdAsking = false; });
      }
      for (let r = 0; r < 8; r++) rec[16 + r] = ((kbdLocal[r * 2] | (kbdLocal[r * 2 + 1] << 8)) << 16) >> 16;
      return;
    }
    for (let r = 0; r < 8; r++) rec[16 + r] = ((M.HEAPU8[kbd + 4 + r * 2] | (M.HEAPU8[kbd + 5 + r * 2] << 8)) << 16) >> 16;
  }
  const origSimulate = gm.simulateInput.bind(gm);
  gm.simulateInput = (player, index, value) => {
    if (index >= KEYS || player < 0 || player > 3) return;   // hotkeys (states, fast forward, rewind) would desync
    if (kbd && index >= 16) return;      // the axis words carry the keyboard
    localBy[player][index] = value;
    if (solo) return;                    // solo: each pad stays its own player
    let v = 0;
    for (const p of localBy) if (Math.abs(p[index]) > Math.abs(v)) v = p[index];
    local[index] = v;
  };

  // ---- transport ----------------------------------------------------------
  const peers = new Map();       // host: userId -> peer ; guest: hostId -> peer
  function sendCtl(obj, peer) {
    const s = typeof obj === "string" || obj instanceof ArrayBuffer ? obj : JSON.stringify(obj);
    for (const p of peer ? [peer] : players()) if (p.ctl?.readyState === "open") p.ctl.send(s);
  }
  const players = () => [...peers.values()].filter((p) => !p.spectator);
  function broadcastInputs(buf, except) {
    for (const p of players()) if (p !== except && p.inp?.readyState === "open") {
      try { p.inp.send(buf); } catch {}
    }
  }

  function wire(peer) {
    const onIn = (e) => {
      // testing aid: window.__rcadeSyncLag = ms delays incoming inputs (forces rollbacks)
      if (window.__rcadeSyncLag > 0 && !e.delayed) {
        const lagged = { data: e.data, delayed: true };
        setTimeout(() => onIn(lagged), window.__rcadeSyncLag);
        return;
      }
      if (peer.spectator) return;          // spectators don't play
      const p = unpackInputs(e.data);
      if (!p) return;
      if (isHost) { if (p.slot !== peer.slot) return; broadcastInputs(e.data, peer); }   // relay to the others
      onInputs(p);
    };
    peer.inp.binaryType = "arraybuffer";
    peer.ctl.binaryType = "arraybuffer";
    peer.inp.onmessage = onIn;
    peer.ctl.onmessage = (e) => onCtl(peer, e.data);
    peer.ctl.onopen = () => { if (!isHost && !peer.readySent) { peer.readySent = true; sendCart(); sendCtl({ t: "ready", slot: mySlot }); } };
    // (a guest wires up once both channels are there: the control one may have opened already,
    // its open event gone by; the desktop app's WebRTC opens them in another order)
    if (peer.ctl.readyState === "open") peer.ctl.onopen();
  }

  // link cable: the host starts both machines, so it needs this player's save
  function sendCart() {
    const c = o.cart;
    if (!c) return;
    sendCtl({ t: "cart", rtc: c.rtc || 0, size: c.sram?.length || 0 });
    for (let i = 0; i < (c.sram?.length || 0); i += CHUNK) sendCtl(c.sram.slice(i, i + CHUNK).buffer);
  }

  const sigLog = { in: 0, hellos: 0, err: "" };   // (shown by debug(): a session that never connects)
  async function handleSignal(from, data) {
    sigLog.in++;
    if (data?.hello) sigLog.hellos++;
    try { await answerSignal(from, data); } catch (e) { sigLog.err = String(e?.message || e).slice(0, 120); console.warn("signal", e); }
  }
  async function answerSignal(from, data) {
    if (isHost) {
      const peer = peers.get(from);
      if (data.hello) {
        if (peer && ["connected", "connecting", "new"].includes(peer.pc.connectionState) && Date.now() - peer.started < 15000) return;
        if (peer?.pc.connectionState === "connected") return;
        if (peer) drop(from, false);
        if (data.watch) await connect(from, null, data.name, true);
        else if (!solo) await connect(from, Number(data.slot), data.name);
      } else if (data.sid && peer?.sid !== data.sid) {
        return;
      } else if (data.answer) {
        try { await peer?.pc.setRemoteDescription(data.answer); await remoteSet(peer?.pc); } catch {}
      } else if (data.candidate) {
        await addIce(peer?.pc, data.candidate);
      } else if (data.bye) drop(from, true);
    } else {
      if (from !== hostId) return;
      if (data.offer) {
        peers.get(hostId)?.pc.close();
        const pc = new RTCPeerConnection({ iceServers });
        const peer = { pc, sid: data.sid, slot: 0 };
        peers.set(hostId, peer);
        pc.ondatachannel = (e) => {
          if (e.channel.label === "in") peer.inp = e.channel; else peer.ctl = e.channel;
          if (peer.inp && peer.ctl) wire(peer);
        };
        pc.onicecandidate = (e) => e.candidate && sig.signal(hostId, { candidate: e.candidate, sid: data.sid });
        pc.onconnectionstatechange = () => {
          if (peers.get(hostId)?.pc !== pc) return;
          if (pc.connectionState === "failed") { knock(); }
        };
        await pc.setRemoteDescription(data.offer);
        await remoteSet(pc);
        await pc.setLocalDescription(await pc.createAnswer());
        sig.signal(hostId, { answer: pc.localDescription, sid: data.sid });
        stopKnock();
      } else if (data.sid && data.sid !== peers.get(hostId)?.sid) {
        return;
      } else if (data.candidate) {
        await addIce(peers.get(hostId)?.pc, data.candidate);
      } else if (data.bye) {
        stopKnock();
        o.onStatus?.({ phase: "host-left" });
      }
    }
  }
  const sig = o.sig || signaling(lobbyId, handleSignal);
  sig.setHandler?.(handleSignal);

  async function connect(uid, slot, peerName, spectator = false) {
    const pc = new RTCPeerConnection({ iceServers });
    const sid = Math.random().toString(36).slice(2, 10);
    const peer = { pc, sid, slot, uid, name: peerName, started: Date.now(), ready: false, spectator };
    peers.set(uid, peer);
    // players: unordered, never retransmitted (each packet repeats recent frames);
    // spectators: in order and reliable, since they only play confirmed frames
    peer.inp = pc.createDataChannel("in", spectator ? { ordered: true } : { ordered: false, maxRetransmits: 0 });
    peer.ctl = pc.createDataChannel("ctl", { ordered: true });
    wire(peer);
    pc.onicecandidate = (e) => e.candidate && sig.signal(uid, { candidate: e.candidate, sid });
    pc.onconnectionstatechange = () => {
      if (peers.get(uid)?.pc !== pc) return;
      if (["failed", "closed"].includes(pc.connectionState)) drop(uid, true);
    };
    await pc.setLocalDescription(await pc.createOffer());
    sig.signal(uid, { offer: pc.localDescription, sid });
  }

  function drop(uid, announce) {
    const p = peers.get(uid);
    if (!p) return;
    try { p.pc.close(); } catch {}
    peers.delete(uid);
    if (p.spectator) { reportSpectators(); return; }
    if (announce && running && isHost && slots.includes(p.slot)) {
      // from the first frame we don't have, they hold nothing
      const from = known(p.slot) + 1;
      playerLeft(p.slot, from);
      sendCtl({ t: "left", slot: p.slot, from });
    }
  }

  function playerLeft(slot, from) {
    dropped.set(slot, from);
    for (let f = from; f < L; f++) check(slot, f);
    o.onStatus?.({ phase, left: slot });
  }

  // guests keep knocking until the host's game is up and answers
  let knockTimer = 0;
  function knock() {
    stopKnock();
    const k = () => sig.signal(hostId, { hello: true, slot: mySlot, name });
    k(); knockTimer = setInterval(k, 2000);
  }
  function stopKnock() { clearInterval(knockTimer); }

  // ---- control messages ----------------------------------------------------
  let incoming = null;           // state transfer in progress (guest)

  function onCtl(peer, raw) {
    if (raw instanceof ArrayBuffer) {         // a chunk of game state (or of a guest's save)
      if (isHost) {
        const c = peer.cart;
        if (c && c.got + raw.byteLength <= c.sram.length) { c.sram.set(new Uint8Array(raw), c.got); c.got += raw.byteLength; }
        return;
      }
      if (!incoming) return;
      incoming.parts.push(new Uint8Array(raw));
      incoming.got += raw.byteLength;
      if (incoming.got >= incoming.size) applyState();
      return;
    }
    const m = JSON.parse(raw);
    switch (m.t) {
      // host side
      case "watch-ready":
        if (peer.spectator) { sendSpecState(peer); reportSpectators(); }
        break;
      case "cart":
        if (o.loadCarts && !running && m.size <= 262144) peer.cart = { sram: new Uint8Array(m.size), rtc: m.rtc, got: 0 };
        break;
      case "ready":
        if (running) { sendCtl({ t: "busy" }, peer); break; }   // rejoining a running game: not yet supported
        peer.ready = true;
        maybeStart();
        break;
      case "resync":                                  // a guest lost track: send them the reference again
        if (running && peer.ready) sendState("resync", peer);
        break;
      case "repaired":                                // a guest loaded the state a drift had us send
        if (peer.repairFrame === m.frame) peer.repairing = 0;
        if (peer.hashes) for (const f of [...peer.hashes.keys()]) if (f < m.frame) peer.hashes.delete(f);
        break;
      case "loaded":
        peer.loaded = true;
        if (!running && [...peers.values()].every((p) => !p.ready || p.loaded)) go();
        break;
      case "hash":
        (peer.hashes ||= new Map()).set(m.f, m.h);
        compareHashes(m.f);
        break;
      case "need": {                                // resend inputs someone is missing
        resendInputs(m.slot, m.from, peer);
        if (isHost && m.slot !== mySlot) {
          const owner = [...peers.values()].find((p) => p.slot === m.slot);
          if (owner && owner !== peer) sendCtl(m, owner);
        }
        break;
      }
      // guest side
      case "state":
        incoming = { ...m, parts: [], got: 0 };
        if (m.blob) {                  // (a lockstep state, put on the server by the host: see shipState)
          const mine = incoming;
          fetch(`/api/lobbies/${encodeURIComponent(lobbyId)}/state/${m.blob}`, { credentials: "same-origin" })
            .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.arrayBuffer(); })
            .then((b) => { if (incoming !== mine) return; mine.parts.push(new Uint8Array(b)); mine.got = b.byteLength; applyState(); })
            .catch((e) => { console.warn("[sync] state download failed", e); if (incoming === mine) { incoming = null; requestResync("state download"); } });
        } else if (!m.size) applyState();
        break;
      case "go":
        startClock(m.frame);
        break;
      case "left":
        playerLeft(m.slot, m.from);
        break;
      case "busy":
        o.onStatus?.({ phase: "busy" });
        break;
    }
  }

  function resendInputs(slot, from, peer) {
    const k = known(slot);
    if (!conf.has(slot) || k < from) return;
    for (let f = from; f <= k; f += SEND_WINDOW) {
      const recs = [];
      for (let g = f; g <= Math.min(k, f + SEND_WINDOW - 1); g++) recs.push(getConf(slot, g) || ZERO);
      if (peer.inp?.readyState === "open") peer.inp.send(packInputs(slot, RESENT, f, recs));
    }
  }

  function askForInputs(slotsBehind) {
    for (const s of slotsBehind) sendCtl({ t: "need", slot: s, from: known(s) + 1 });
  }

  // host: everyone who said hello is ready -> send the reference state
  let expected = new Set(slots.filter((s) => s !== mySlot));
  let startTimer = 0;
  function maybeStart() {
    const ready = new Set([...peers.values()].filter((p) => p.ready).map((p) => p.slot));
    const all = [...expected].every((s) => ready.has(s));
    if (all) { clearTimeout(startTimer); sendState("start"); }
    else if (ready.size && !startTimer && !o.loadCarts) {   // (a link cable needs both)
      // someone never showed up: start without them after a while
      startTimer = setTimeout(() => { if (!running) sendState("start"); }, 25000);
    }
  }

  function sendState(kind, only) {
    if (kind === "start") {
      slots = [mySlot, ...[...peers.values()].filter((p) => p.ready).map((p) => p.slot)].sort();
      for (const s of slots) track(s);
      o.loadCarts?.(new Map([[mySlot, o.cart], ...[...peers.values()].map((p) => [p.slot, p.cart])]));
      L = 0; M._rcade_set_frame(0); lastLocal = L + DELAY - 1;
    }
    // the state from just before frame F, confirmed for everyone
    let F, bytes;
    if (M.rcadeNative) {
      // the desktop app's engine: its states and save RAM come back asynchronously
      F = kind === "start" ? 0 : Math.min(M._rcade_frame(), Math.min(...slots.map(known)) + 1);
      Promise.all([kind === "start" ? M.rcadeSaveNow() : M.rcadeSnapshot(F), M.rcadeSram()]).then(([st, sram]) => {
        if (!st) { setTimeout(() => sendState(kind, only), 100); return; }
        shipState(kind, only, F, st, sram);
      });
      if (kind === "start") phase = "syncing";
      return;
    }
    if (kind === "start") {
      F = 0;
      const n = M._rcade_serialize_size(), ptr = M._malloc(n);
      M._rcade_serialize(ptr, n);
      bytes = M.HEAPU8.slice(ptr, ptr + n);
      // load it here too: some cores rewrite a few fields when a state loads
      // (FBNeo's Neo Geo does), so every machine starts from the loaded form
      M._rcade_unserialize(ptr, n);
      M._free(ptr);
    } else {
      const minKnown = Math.min(...slots.map(known));
      F = Math.min(M._rcade_frame(), minKnown + 1);
      const ptr = M._rcade_snapshot_ptr(F);
      if (!ptr) { setTimeout(() => sendState(kind, only), 100); return; }
      bytes = M.HEAPU8.slice(ptr, ptr + M._rcade_serialize_size());
    }
    const sramSize = M._rcade_memory_size?.(0) || 0;
    const sp = sramSize ? M._rcade_memory_ptr(0) : 0;
    shipState(kind, only, F, bytes, sramSize ? M.HEAPU8.subarray(sp, sp + sramSize) : null);
  }

  function shipState(kind, only, F, bytes, sram) {
    // The host's save RAM rides along: some cores keep it out of their states
    // (PlayStation memory cards), and a guest booted with its own saves.
    const stateSize = bytes.length;
    if (sram?.length) {
      const both = new Uint8Array(stateSize + sram.length);
      both.set(bytes); both.set(sram, stateSize);
      bytes = both;
    }
    const targets = only ? [only] : [...peers.values()].filter((p) => p.ready);
    for (const p of targets) p.loaded = false;
    if (kind === "resync") for (const p of targets) { p.repairing = performance.now(); p.repairFrame = F; }
    const send = (data, z) => {
      // lockstep states (PS2 50 MB, Wii 176 MB) go through the server: the app's WebRTC moved one
      // at ~1.5 MB/s (a 35 s freeze for a PS2 resync, 2026-12-23); the players fetch it by its key
      if (lockstep && lobbyId && data.length > 1 << 20) {
        const key = Math.random().toString(36).slice(2, 12);
        fetch(`/api/lobbies/${encodeURIComponent(lobbyId)}/state/${key}`, { method: "PUT", body: data, credentials: "same-origin" })
          .then((r) => {
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            for (const p of targets) {
              sendCtl({ t: "state", kind, frame: F, size: data.length, z, stateSize, slots, delay: DELAY, options: o.getOptions?.() || {}, fps, blob: key }, p);
              for (const s of slots) resendInputs(s, F, p);
            }
          })
          .catch((e) => { console.warn("[sync] state upload failed, sending it directly", e); sendDirect(data, z); });
        return;
      }
      sendDirect(data, z);
    };
    const sendDirect = (data, z) => {
      for (const p of targets) {
        sendCtl({ t: "state", kind, frame: F, size: data.length, z, stateSize, slots, delay: DELAY, options: o.getOptions?.() || {}, fps }, p);
        for (let i = 0; i < data.length; i += CHUNK) sendCtl(data.slice(i, i + CHUNK).buffer, p);
        // inputs everyone has confirmed since F, so they can replay up to now
        for (const s of slots) resendInputs(s, F, p);
      }
    };
    // big states (N64: 8 MB, mostly empty) go compressed: a fraction of the
    // time on a home upload
    if (bytes.length >= ZIP_MIN && typeof CompressionStream === "function")
      squeeze(bytes, "CompressionStream").then((d) => send(d, 1), () => send(bytes, 0));
    else send(bytes, 0);
    if (kind === "start" && !M.rcadeNative) phase = "syncing";
    stats.resyncs += kind === "resync" ? 1 : 0;
  }

  function applyState() {
    const m = incoming; incoming = null;
    const bytes = new Uint8Array(m.size);
    let o2 = 0; for (const part of m.parts) { bytes.set(part, o2); o2 += part.length; }
    if (m.z) squeeze(bytes, "DecompressionStream").then((b) => loadState(m, b), (e) => console.warn("[sync] state did not unpack", e));
    else loadState(m, bytes);
  }

  function loadState(m, bytes) {
    if (m.kind === "start" || !running) {
      o.setOptions?.(m.options || {});
      DELAY = m.delay ?? DELAY;
      slots = m.slots;
      for (const s of slots) track(s);
    }
    // the host's save RAM first (see sendState), then its state
    const stateSize = m.stateSize ?? m.size;
    const sram = bytes.subarray(stateSize);
    let ok = true;
    if (M.rcadeNative) {
      // the app's engine: queued in order with what follows (the frame count, the grants)
      M.rcadeLoad(bytes.subarray(0, stateSize), sram).then((done) => { if (!done) console.warn("[sync] state did not load"); });
    } else {
      if (sram.length && (M._rcade_memory_size?.(0) || 0) === sram.length) M.HEAPU8.set(sram, M._rcade_memory_ptr(0));
      const ptr = M._malloc(stateSize);
      M.HEAPU8.set(bytes.subarray(0, stateSize), ptr);
      ok = M._rcade_unserialize(ptr, stateSize);
      M._free(ptr);
    }
    M._rcade_set_frame(m.frame);
    if (m.kind === "start" || !running) {
      L = m.frame; lastLocal = L + DELAY - 1; replay = null;
      sendCtl({ t: "loaded" });
    } else {
      // repair: re-run from the host's frame up to where we are
      // (lockstep: the host's state can be from a frame or two past ours, as it runs a frame
      // once our input for it is in; we carry on from there)
      if (m.frame > L) { L = m.frame; lastLocal = Math.max(lastLocal, L + DELAY - 1); }
      replay = m.frame < L ? { from: m.frame, to: L } : null;   // (tick, 1b)
      stats.resyncs++;
      hashes.clear();
      sendCtl({ t: "repaired", frame: m.frame });
    }
    if (!ok) console.warn("[sync] state did not load");
  }

  function go() {
    phase = "running";
    sendCtl({ t: "go", frame: 0 });
    startClock(0);
  }

  function startClock(frame) {
    L = Math.max(L, frame);
    t0 = performance.now() - L * frameMs;
    running = true;
    phase = "running";
    o.onStatus?.({ phase: "running", frame: L });
  }

  function compareHashes(f) {
    if (!isHost) return;
    const mine = hashes.get(f);
    if (mine === undefined) return;
    for (const p of peers.values()) {
      const theirs = p.hashes?.get(f);
      if (theirs === undefined) continue;
      p.hashes.delete(f);
      // (a repair on its way: the guest's fingerprints from before it loads still differ.
      // A lockstep state, 50-176 MB through the server, takes seconds: sending another each
      // second replaced the one the guest was fetching, and none loaded, PS2 2026-12-23)
      if (p.repairing && (f < p.repairFrame || performance.now() - p.repairing < 20000)) continue;
      if (theirs !== mine && !window.__rcadeSyncNoRepair) {
        console.warn(`[sync] P${p.slot + 1} drifted at frame ${f}, resending state`);
        sendState("resync", p);
        return;
      }
    }
  }

  function requestResync(why) {
    console.warn("[sync] need state:", why);
    if (!isHost) sendCtl({ t: "resync" });
  }

  // ---- spectators -----------------------------------------------------------
  // A spectator gets the state from just before frame F (confirmed for
  // everyone) and then every frame's confirmed inputs, in order.
  const SPEC_REC = 4 * REC;
  function sendSpecState(peer, current = false) {
    if (!running || (rollbackTo !== null && !current)) { setTimeout(() => peers.has(peer.uid) && sendSpecState(peer, current), 150); return; }
    let F, bytes;
    if (M.rcadeNative) {
      if (lockstep) current = true;   // (no snapshots to send from: the state as it is now)
      F = current ? M._rcade_frame() : Math.min(M._rcade_frame() - 1, Math.min(...slots.map(known)) + 1);
      if (!current && F <= 0) { setTimeout(() => peers.has(peer.uid) && sendSpecState(peer), 150); return; }
      (current ? M.rcadeSaveNow() : M.rcadeSnapshot(F)).then((st) => {
        if (!st) { setTimeout(() => peers.has(peer.uid) && sendSpecState(peer, current), 150); return; }
        shipSpecState(peer, F, st);
      });
      return;
    }
    if (current) {                     // solo, right after a load/reset: the state as it is now
      F = M._rcade_frame();
      const n = M._rcade_serialize_size(), ptr = M._malloc(n);
      M._rcade_serialize(ptr, n);
      bytes = M.HEAPU8.slice(ptr, ptr + n);
      // load it here too: some cores rewrite a few fields when a state loads
      // (FBNeo's Neo Geo does), so every machine starts from the loaded form
      M._rcade_unserialize(ptr, n);
      M._free(ptr);
    } else {
      const minKnown = Math.min(...slots.map(known));
      F = Math.min(M._rcade_frame() - 1, minKnown + 1);
      const ptr = F > 0 ? M._rcade_snapshot_ptr(F) : 0;
      if (!ptr) { setTimeout(() => peers.has(peer.uid) && sendSpecState(peer), 150); return; }
      bytes = M.HEAPU8.slice(ptr, ptr + M._rcade_serialize_size());
    }
    shipSpecState(peer, F, bytes);
  }

  function shipSpecState(peer, F, bytes) {
    sendCtl({ t: "state", kind: "watch", frame: F, size: bytes.length, options: o.getOptions?.() || {}, fps }, peer);
    for (let i = 0; i < bytes.length; i += CHUNK) sendCtl(bytes.slice(i, i + CHUNK).buffer, peer);
    peer.specNext = F;
    reportSpectators();
  }

  function feedSpectators() {
    const confirmed = Math.min(...slots.map(known));
    for (const p of peers.values()) {
      if (!p.spectator || p.specNext == null || p.inp?.readyState !== "open") continue;
      if (p.inp.bufferedAmount > 256 * 1024) continue;          // slow link: let it drain
      while (p.specNext <= confirmed) {
        const n = Math.min(60, confirmed - p.specNext + 1);
        const buf = new ArrayBuffer(7 + n * SPEC_REC), d = new DataView(buf);
        d.setUint8(0, 2); d.setUint32(1, p.specNext, true); d.setUint16(5, n, true);
        for (let i = 0; i < n; i++) {
          for (let s = 0; s < 4; s++) {
            const rec = (slots.includes(s) && getConf(s, p.specNext + i)) || ZERO;
            let mask = 0;
            for (let k = 0; k < 16; k++) if (rec[k]) mask |= 1 << k;
            const off = 7 + i * SPEC_REC + s * REC;
            d.setUint16(off, mask, true);
            for (let k = 0; k < 8; k++) d.setInt16(off + 2 + k * 2, rec[16 + k], true);
          }
        }
        try { p.inp.send(buf); } catch { break; }
        p.specNext += n;
      }
    }
  }

  function reportSpectators() {
    o.onSpectators?.([...peers.values()].filter((p) => p.spectator && p.specNext != null).map((p) => p.name || "Someone"));
  }

  // ---- go -----------------------------------------------------------------
  M._rcade_step_mode(1);           // freeze until everyone is in
  audioCushion(M, true);
  // ...after one frame: some cores (N64) start their emulation on the first
  // frame and can't save or load before it. The frame count is reset when the
  // game starts, so this frame doesn't count.
  // (lockstep: 60, as PCSX2 loads a state exactly only once it has run a few frames of its own
  // boot; with fewer it drifts from the host from the first second, engine/step.rs)
  M._rcade_grant_frames(lockstep ? 60 : 1);
  if (lockstep) M.rcadeLockstep?.(true);
  track(mySlot);
  for (const s of slots) track(s);
  if (!isHost) knock();
  raf = requestAnimationFrame(fallbackLoop);
  phase = isHost ? "waiting" : "connecting";
  if (solo) {                       // switch the running game over, seamlessly
    M._rcade_set_frame(0); L = 0; lastLocal = -1;
    startClock(0);
  } else o.onStatus?.({ phase });

  // ping, from the connection itself
  const rttTimer = setInterval(async () => {
    for (const p of players()) {
      try {
        (await p.pc.getStats()).forEach((r) => {
          if (r.type === "candidate-pair" && r.nominated && r.currentRoundTripTime != null) stats.rtt = Math.round(r.currentRoundTripTime * 1000) + 2 * (window.__rcadeSyncLag || 0);   // (the lag testing aid counts, both ways)
        });
      } catch {}
    }
    adaptDelay();
  }, 2000);

  const api = {
    solo,
    handleSignal,
    stats: () => ({ ...stats, frame: L, delay: DELAY, phase, players: slots.length, spectators: [...peers.values()].filter((p) => p.spectator).length }),
    /** Fast forward for solo games (RetroArch's own would stall the step loop). */
    setSpeed(r) {
      const now = performance.now();
      speed = Math.max(0.25, Math.min(8, r || 1));
      t0 = now - (L * frameMs) / speed;
    },
    /** Solo: after loading a state or resetting, spectators need the new state. */
    resyncSpectators() {
      for (const p of peers.values()) if (p.spectator && p.specNext != null) sendSpecState(p, true);
    },
    end() {
      running = false;
      cancelAnimationFrame(raf);
      M.rcadeTick = null;
      clearInterval(rttTimer); stopKnock(); clearTimeout(startTimer);
      for (const [uid] of peers) sig.signal(uid, { bye: true });
      if (solo) sig.setHandler?.(null);
      for (const p of peers.values()) try { p.pc.close(); } catch {}
      peers.clear();
      gm.simulateInput = origSimulate;
      if (kbdNative) M.rcadeMemSet(KBD, 0, new Uint8Array(4));   // the keyboard goes straight to the computer again
      else if (kbd) M.HEAP32[kbd >> 2] = 0;
      try { M._rcade_step_mode(0); } catch {}
      audioCushion(M, false);
      if (isHost && !solo) sig.send("end");
      if (!o.sig) setTimeout(() => sig.close(), 300);
    },
    state: () => {                    // testing aid: hashes of RAM and of the full state right now
      if (M.rcadeNative) return null;
      const h = (p, n) => { let x = 2166136261; for (let i = 0; i < n; i++) x = Math.imul(x ^ M.HEAPU8[p + i], 16777619); return x >>> 0; };
      const n = M._rcade_serialize_size(), p = M._malloc(n); M._rcade_serialize(p, n);
      const bytes = M.HEAPU8.slice(p, p + n); const full = h(p, n); M._free(p);
      return { frame: M._rcade_frame(), ram: h(M._rcade_memory_ptr(2), M._rcade_memory_size(2)), full, bytes: Array.from(bytes) };
    },
    debug: () => ({ sig: { ...sigLog, ws: sig.state?.() }, local: Array.from(local).join(""), L, ran: M._rcade_frame(), hashes: [...hashes.entries()].slice(-4), stats: { ...stats }, known: Object.fromEntries(slots.map((s) => [s, known(s)])), phase, peers: [...peers.values()].map((p) => ({ slot: p.slot, spectator: !!p.spectator, specNext: p.specNext, inpBuffered: p.inp?.bufferedAmount, ctlBuffered: p.ctl?.bufferedAmount, pc: p.pc.connectionState, inp: p.inp?.readyState, ctl: p.ctl?.readyState })) }),
  };
  window.__rcadeSync = api;
  return api;
}
