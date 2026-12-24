// Link cable saves. Both browsers run both machines (Game Boys, Game Boy Advances, Game Gears, Neo Geo Pockets), so each can read both
// cartridges' save memory at exactly the same frame. A player only uploads
// their own, named together with the other's ("pair"); the server stores both
// in one step once both players sent the same pair (backend/app/lobby.py).
// So a trade is either in both saves or in neither.
import { deviceHeaders } from "../lib/device.js";

const STEADY = 180;        // frames a pair must stay unchanged: a game is never caught while writing its save

let table = null;
function crc32(b) {
  if (!table) {
    table = new Uint32Array(256);
    for (let i = 0; i < 256; i++) { let c = i; for (let k = 0; k < 8; k++) c = c & 1 ? (c >>> 1) ^ 0xedb88320 : c >>> 1; table[i] = c >>> 0; }
  }
  let c = 0xffffffff;
  for (let i = 0; i < b.length; i++) c = table[(c ^ b[i]) & 255] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

/** The save memory and clock inside one machine's part of a saved state: a list
 *  of "label\0", 3-byte length, data (libgambatte/src/statesaver.cpp). */
function cartIn(bytes, from, to) {
  const out = { sram: null, rtc: 0 };
  let p = from + 2;
  p += 3 + ((bytes[p] << 16) | (bytes[p + 1] << 8) | bytes[p + 2]);      // a picture, empty here
  while (p < to) {
    let label = "";
    while (p < to && bytes[p]) label += String.fromCharCode(bytes[p++]);
    p++;
    const n = (bytes[p] << 16) | (bytes[p + 1] << 8) | bytes[p + 2];
    p += 3;
    if (label === "sram") out.sram = bytes.slice(p, p + n);
    else if (label === "rtcbase") for (let i = 0; i < n; i++) out.rtc = out.rtc * 256 + bytes[p + i];
    p += n;
  }
  return out;
}

/** Game Boy Advance, Game Gear and Neo Geo Pocket (cores/patches/mgba.py, genesis_plus_gx.py, mednafen_ngp.py): each
 *  machine's save memory sits at a fixed place in a state, which the core gives as
 *  sizes 0x222 / 0x223. No clock is kept. */
function placedCart(M, bytes, machine, n) {
  const at = M._rcade_memory_size(0x222 + machine);
  return { sram: bytes.slice(at, at + n), rtc: 0 };
}

const ID = [0, 0x100];     // _rcade_memory_ptr: + 0 save memory, + 1 clock

/** Put a player's save (and clock) into their Game Boy. The machines are reset afterwards. */
export function loadCart(M, machine, cart) {
  if (M.rcadeNative) {
    // the desktop app's engine: written in order with the reset that follows
    const n = M._rcade_memory_size(ID[machine]);
    if (n && cart?.sram?.length) M.rcadeMemSet(ID[machine], 0, cart.sram.subarray(0, n));
    if (cart?.rtc && M._rcade_memory_size(ID[machine] + 1) === 8) {
      const d = new DataView(new ArrayBuffer(8));
      d.setUint32(0, cart.rtc >>> 0, true);
      d.setUint32(4, Math.floor(cart.rtc / 4294967296), true);
      M.rcadeMemSet(ID[machine] + 1, 0, new Uint8Array(d.buffer));
    }
    return;
  }
  const n = M._rcade_memory_size(ID[machine]), p = M._rcade_memory_ptr(ID[machine]);
  if (n && p && cart?.sram?.length) M.HEAPU8.set(cart.sram.subarray(0, n), p);
  if (cart?.rtc && M._rcade_memory_size(ID[machine] + 1) === 8) {
    const d = new DataView(M.HEAPU8.buffer, M._rcade_memory_ptr(ID[machine] + 1), 8);
    d.setUint32(0, cart.rtc >>> 0, true);
    d.setUint32(4, Math.floor(cart.rtc / 4294967296), true);
  }
}

/**
 * @param o.M, o.mySlot, o.run   the core, our machine (0 or 1), this game's id on the server
 * @param o.name, o.base         our save's file name, and the sha1 of the save we brought
 * @param o.onStored (answer)    both saves were stored
 * @param o.onTrouble (text)     the pair hasn't been stored for a while
 */
export function linkSaver({ M, mySlot, run, name, base, onStored, onTrouble }) {
  let cur = null;            // { pair, mine, rtc, since }
  let stored = null;         // the pair on the server
  let sending = false, seen = -1, waiting = 0, warned = false, over = false;
  const size1 = M._rcade_memory_size(0x220), size2 = M._rcade_memory_size(0x221);
  const sram = ID.map((id) => M._rcade_memory_size(id)), clock = ID.map((id) => M._rcade_memory_size(id + 1) === 8);
  const none = !sram[0] && !sram[1];
  const placed = M._rcade_memory_size(0x223) > 0;   // (Game Boy: found inside each machine's part)

  async function send() {
    const c = cur;
    sending = true;
    try {
      const r = await fetch(`/api/link/${run}/save`, { method: "PUT", credentials: "same-origin", body: c.mine, headers: {
        "Content-Type": "application/octet-stream", "X-Link-Pair": c.pair, "X-Save-Name": encodeURIComponent(name),
        "X-Save-Base": base || "", "X-Save-Rtc": c.rtc ? String(c.rtc) : "", ...deviceHeaders() } });
      const a = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(a.detail || `error ${r.status}`);
      if (a.stored) {
        stored = c.pair;
        if (a.sha1) base = a.sha1;
        waiting = 0; warned = false;
        onStored?.(a);
      }
    } catch (e) {
      console.warn("[link] save:", e.message);
      await new Promise((ok) => setTimeout(ok, 2000));
    } finally { sending = false; }
  }

  return {
    /** Called about once a second with a frame everyone agrees on (sync.js). */
    settled(frame, ptr) {
      if (none || over) return;
      // the desktop app's engine: the snapshot comes back a moment later
      if (M.rcadeNative) { M.rcadeSnapshot(frame + 1).then((b) => { if (b && !over) settle(frame, b); }); return; }
      settle(frame, M.HEAPU8.subarray(ptr, ptr + (placed ? M._rcade_memory_size(0x223) + sram[1] : size1 + size2)));
    },
    /** Leaving: give the newest in-game save time to be stored for both. False if it wasn't. */
    finish,
    /** The other player is gone: what the server has is final. */
    stop() { over = true; },
  };

  function settle(frame, bytes) {
    const carts = (placed ? [0, 1].map((i) => placedCart(M, bytes, i, sram[i])) : [cartIn(bytes, 0, size1), cartIn(bytes, size1, size1 + size2)]).map((c, i) => ({
      sram: sram[i] && c.sram ? c.sram.subarray(0, sram[i]) : new Uint8Array(0), rtc: clock[i] && sram[i] ? c.rtc : 0 }));
    // every Game Gear and Neo Geo Pocket cartridge has save memory to the core: both still
    // blank (Game Gear 0xff, Neo Geo Pocket zeros), nothing to keep
    if (!stored && carts.every((c) => c.sram.every((b) => b === 0xff) || c.sram.every((b) => b === 0))) return;
    const pair = carts.map((c) => (c.sram.length ? `${crc32(c.sram)}:${c.sram.length}:${c.rtc}` : "-")).join(",");
    if (pair !== cur?.pair) cur = { pair, mine: carts[mySlot].sram, rtc: carts[mySlot].rtc, since: frame };
    seen = frame;
    if (pair === stored) { waiting = 0; return; }
    if (frame - cur.since < STEADY) return;
    waiting ||= performance.now();
    if (!warned && performance.now() - waiting > 25000) { warned = true; onTrouble?.("The last in-game save isn't stored yet. Trying again…"); }
    if (!sending) send();
  }

  async function finish(ms = 9000) {
    if (none || seen < 0) return true;
    const from = M._rcade_frame(), end = performance.now() + ms;
    while (performance.now() < end && !over) {
      if (seen >= from && cur.pair === stored) return true;
      await new Promise((ok) => setTimeout(ok, 100));
    }
    return cur?.pair === stored;
  }
}
