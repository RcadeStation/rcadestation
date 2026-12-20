// Disc games start at once instead of downloading the whole disc first.
//
// The emulator gets a "lazy" file: each read it makes is served from the
// pieces we already have, and a missing piece is fetched from the server on
// the spot (a byte-range request). Meanwhile the rest of the disc downloads in
// the background, nearest to where the game is reading first, so later reads
// rarely wait. Once every piece is here the whole disc goes into the on-device
// game cache (romCache.js), and the next launch needs no network at all.
//
// CHD discs suit this well: they are made of small compressed blocks the core
// reads on demand. Plain ISO/CSO (PSP) work the same way.
//
// The PSP is different: its core reads the disc from its own threads, and a
// read waiting on the page there can stall everything (the page may itself be
// waiting on that thread). So our PSP core streams the disc itself (see
// cores/patches/ppsspp.py): it gets a small stand-in file naming the disc's
// URL, fetches what it's missing from its own threads, and this page feeds it
// the rest of the disc in the background (CoreFeed below).

import { isAppleMobile } from "./applemem.js";
import * as romCache from "./romCache.js";

const CHUNK = 1 << 20;          // pieces of 1 MB
// A read the game waits on fetches only the 64 KB around it (a CD-ROM block is 2 to 20 KB):
// over Wi-Fi or the internet a whole 1 MB piece kept the game frozen for a few hundred ms.
// A game that keeps reading straight on (a level loading) gets twice as much each time, up
// to 256 KB, so it isn't held up by a trip to the server every 64 KB. Larger competes with
// the background download, which brings whole pieces. Tested on throttled links: on
// 100 Mbit Wi-Fi a 4 MB level load still takes 0.8 s and no wait is over 80 ms (1 MB
// pieces: 290 ms); on 20 Mbit with 30 ms of latency none is over 350 ms (1 MB: 1.4 s).
const SUB = 64 << 10;
const PER = CHUNK / SUB;
const MAX_WIN = 4;
const BATCH = 2;                // background requests fetch 2 pieces at a time
const PARALLEL = 2;             // in flight: little queued ahead of a read the game is waiting on
const MIN_STREAM = 24 << 20;    // smaller files simply download
// The device benchmark (bench.js) keeps nothing and only plays a minute: it reads
// ahead this far, then fetches only what the game asks for.
// (iPhone/iPad: every piece handed over stays in the emulator's memory, which Safari keeps to
// about a gigabyte there: a whole 1.6 GB disc in the background filled it and God of War never
// started, Discord bug #8. There the background fetches APPLE_AHEAD pieces round where the game
// reads; the core fetches any other piece itself when the game asks for it)
const APPLE_AHEAD = 160;
const benchAhead = () => (window.__rcadeNoKeep ? 48 : isAppleMobile() ? APPLE_AHEAD : Infinity);

const EXT = /\.(chd|iso|cso)$/i;

/** Should this game file stream? Our own disc-image URLs above the size floor. */
export const streamable = (url, size) =>
  romCache.cacheable(url) && EXT.test(url.split("?")[0]) && size >= MIN_STREAM;

const placeholders = new WeakMap();   // placeholder ArrayBuffer -> DiscStream

/** The stand-in data EmulatorJS gets instead of the disc; see attach(). */
export function placeholder(stream) {
  let buf;
  if (stream instanceof CoreFeed) {
    // read by the core itself: which stream, how big, and where from
    buf = new TextEncoder().encode(`RCADESTREAM2\n${stream.id}\n${stream.size}\n${stream.absUrl}\n`).buffer;
  } else {
    buf = new ArrayBuffer(16);
    new Uint8Array(buf).set([...("RCADESTREAM\0\0\0\0\0")].map((c) => c.charCodeAt(0)));
  }
  placeholders.set(buf, stream);
  return buf;
}

/** Does this core stream discs itself (our PSP core)? */
export const coreStreams = (M) => typeof M?._rcade_stream_offer === "function";
// Firefox sends a worker's network requests through the page's main thread. The
// PSP core fetches from its own threads while the page waits on them, so in
// Firefox both waited forever: a black screen and a frozen tab (bug #8). There
// the disc downloads first instead (with progress; on-device after that).
export const coreCanFetch = () => !/\bFirefox\//.test(navigator.userAgent);

/** The stream behind a placeholder (ArrayBuffer or a view of one), if any. */
export const streamOf = (data) => placeholders.get(data instanceof ArrayBuffer ? data : data?.buffer);

export class DiscStream {
  constructor(url, size) {
    this.url = url;
    this.size = size;
    this.count = Math.ceil(size / CHUNK);
    this.chunks = new Array(this.count);
    this.have = 0;
    this.cursor = 0;            // where the game last read: the background fills from here
    this.waits = 0;             // reads that had to wait for the network (for testing)
    this.inflight = new Set();
    this.subs = new Map();      // 64 KB blocks fetched while the game waited, until their piece arrives
    this.next = -1;             // the block after the last one the game waited for
    this.win = 1;               // blocks to fetch next time it waits there
    this.stopped = false;
    this.onprogress = null;
  }

  /** Copy `n` bytes at `pos` into `dest` (a Uint8Array) at `off`. Synchronous. */
  readInto(dest, off, pos, n) {
    let done = 0;
    while (done < n) {
      const at = pos + done;
      const i = Math.floor(at / CHUNK);
      let c = this.chunks[i], base = i * CHUNK;
      if (!c) {
        const k = Math.floor(at / SUB);
        c = this.subs.get(k) || this.fetchNow(k);
        base = k * SUB;
      }
      const from = at - base;
      const len = Math.min(n - done, c.length - from);
      if (len <= 0) break;
      dest.set(c.subarray(from, from + len), off + done);
      done += len;
    }
    this.cursor = Math.floor((pos + n) / CHUNK);
    // a disc nobody reads (disc 3 of 4) never downloads; one that is read downloads the rest
    // from here on, once its first read is done (started together, the two asked the server
    // for the same piece at once, and the game's first screen waited behind both)
    if (!this.started) this.start();
    return done;
  }

  /** The 64 KB block the game needs right now, and more if it is reading straight on:
   *  a synchronous request (the game waits for it). */
  fetchNow(k) {
    this.waits++;
    this.win = k === this.next ? Math.min(this.win * 2, MAX_WIN) : 1;
    const i = Math.floor(k / PER);
    let n = 1;      // up to the window, the piece's end, and the first block already here
    while (n < this.win && (k + n) % PER && (k + n) * SUB < this.size && !this.subs.has(k + n)) n++;
    this.next = k + n;
    const start = k * SUB, end = Math.min(this.size, start + n * SUB) - 1;
    const x = new XMLHttpRequest();
    x.open("GET", this.url, false);
    // synchronous requests can't ask for binary; read it as 8-bit text
    x.overrideMimeType("text/plain; charset=x-user-defined");
    x.setRequestHeader("Range", `bytes=${start}-${end}`);
    x.send();
    if (x.status !== 206 && x.status !== 200) throw new Error(`disc read failed (${x.status})`);
    const s = x.responseText;
    const skip = x.status === 200 ? start : 0;   // a server without ranges sent the whole file
    const len = end - start + 1;
    const u = new Uint8Array(len);
    for (let b = 0; b < len; b++) u[b] = s.charCodeAt(skip + b) & 0xff;
    for (let j = 0; j < n; j++) this.subs.set(k + j, u.subarray(j * SUB, (j + 1) * SUB));
    // every block of the piece is here: it's a whole piece (counts toward the disc being kept)
    let all = true;
    for (let j = i * PER; j < (i + 1) * PER && j * SUB < this.size; j++) if (!this.subs.has(j)) { all = false; break; }
    if (all) {
      const c = new Uint8Array(Math.min(CHUNK, this.size - i * CHUNK));
      for (let j = 0; j * SUB < c.length; j++) c.set(this.subs.get(i * PER + j), j * SUB);
      this.store(i, c);
    }
    return this.subs.get(k) || this.chunks[i].subarray(k * SUB - i * CHUNK);
  }

  store(i, data) {
    if (this.chunks[i]) return;
    this.chunks[i] = data;
    for (let k = i * PER, e = k + PER; k < e; k++) this.subs.delete(k);
    this.have++;
    this.onprogress?.(this.have / this.count);
    if (this.have === this.count) this.finish();
  }

  /** The next run of missing pieces, starting where the game is reading. */
  nextRun() {
    for (let k = 0; k < this.count; k++) {
      const i = (this.cursor + k) % this.count;
      if (this.chunks[i] || this.inflight.has(i)) continue;
      let j = i;
      while (j + 1 < this.count && j + 1 - i < BATCH && !this.chunks[j + 1] && !this.inflight.has(j + 1)) j++;
      return [i, j];
    }
    return null;
  }

  /** Download the rest of the disc in the background. */
  start() {
    this.started = true;
    let ahead = 0;
    const worker = async () => {
      let fails = 0;
      while (!this.stopped && ahead < benchAhead()) {
        const run = this.nextRun();
        if (!run) return;
        const [a, b] = run;
        for (let i = a; i <= b; i++) this.inflight.add(i);
        try {
          const start = a * CHUNK, end = Math.min(this.size, (b + 1) * CHUNK) - 1;
          const r = await fetch(this.url, { headers: { Range: `bytes=${start}-${end}` }, credentials: "same-origin" });
          if (r.status !== 206) throw new Error(`HTTP ${r.status}`);
          const buf = new Uint8Array(await r.arrayBuffer());
          for (let i = a; i <= b; i++) {
            const off = (i - a) * CHUNK;
            this.store(i, buf.subarray(off, Math.min(buf.length, off + CHUNK)));
          }
          ahead += b - a + 1;
          fails = 0;
        } catch (e) {
          if (++fails > 5) { console.warn("disc stream: background download stopped", e); return; }
          await new Promise((r) => setTimeout(r, 1000 * fails));
        } finally {
          for (let i = a; i <= b; i++) this.inflight.delete(i);
        }
      }
    };
    for (let k = 0; k < PARALLEL; k++) worker();
  }

  stop() { this.stopped = true; }

  /** Every piece is here: keep the whole disc on the device for next time. */
  finish() {
    console.info(`disc stream: complete (${this.waits} reads waited for the network)`);
    romCache.put(this.url, new Blob(this.chunks));
  }
}

/** Turn the file EmulatorJS just wrote at `path` into a lazy view of `stream`. */
export function attach(FS, path, stream) {
  const node = FS.lookupPath(path).node;
  node.contents = null;
  Object.defineProperty(node, "usedBytes", { get: () => stream.size, configurable: true });
  const ops = { ...node.stream_ops };
  ops.read = (s, buffer, offset, length, position) => {
    if (position >= stream.size) return 0;
    return stream.readInto(buffer, offset, position, Math.min(length, stream.size - position));
  };
  ops.write = () => { throw new FS.ErrnoError(63); };   // a disc is read-only
  ops.mmap = () => { throw new FS.ErrnoError(43); };  // cores read discs, they never map them
  node.stream_ops = ops;
}

let nextId = 1;

/**
 * A disc the core streams itself (PSP). The core fetches what it needs right
 * now; this downloads the rest in the background, nearest to where the game is
 * reading first, and hands each piece to the core. Pieces are kept as Blobs
 * (the browser can hold those outside the page's memory) and become the
 * on-device copy once the disc is complete.
 */
export class CoreFeed {
  constructor(url, size) {
    this.url = url;
    this.absUrl = new URL(url, location.href).href;
    this.size = size;
    this.id = nextId++;
    this.count = Math.ceil(size / CHUNK);
    this.parts = new Array(this.count);
    this.have = 0;
    this.inflight = new Set();
    this.stopped = false;
    this.fetched = 0;       // pieces this page downloaded (the rest came from the core)
    this.onprogress = null;
  }

  /** Start feeding once the core is up; `getModule` returns its Module. */
  async start(getModule) {
    if (this.started) return;
    this.started = true;
    let M;
    for (let t = 0; t < 600 && !this.stopped; t++) {   // up to a minute
      M = getModule();
      if (coreStreams(M)) break;
      await new Promise((r) => setTimeout(r, 100));
    }
    if (!coreStreams(M)) return;
    this.M = M;
    for (let k = 0; k < PARALLEL; k++) this.worker();
  }

  stop() { this.stopped = true; }

  keep(i, bytes) {
    if (!this.parts || this.parts[i]) return;
    this.parts[i] = new Blob([bytes]);
    this.have++;
    this.onprogress?.(this.have / this.count);
    if (this.have === this.count) this.finish();
  }

  /** A piece the core already holds (it fetched it on its own): copy it out. */
  takeFromCore(i) {
    const M = this.M, ptr = M._rcade_stream_ptr(this.id, i);
    if (!ptr) return false;
    M._rcade_stream_views();
    const len = Math.min(CHUNK, this.size - i * CHUNK);
    this.keep(i, M.HEAPU8.slice(ptr, ptr + len));
    return true;
  }

  /** Hand a downloaded piece to the core (it copies nothing: the memory is its now). */
  give(i, bytes) {
    const M = this.M;
    if (!M._rcade_stream_has(this.id, i)) {
      const ptr = M._malloc(bytes.length);
      if (ptr) {
        M._rcade_stream_views();
        M.HEAPU8.set(bytes, ptr);
        M._rcade_stream_offer(this.id, i, ptr);
      }
    }
    this.keep(i, bytes);
  }

  nextRun() {
    if (!this.parts) return null;   // complete
    const cursor = this.M._rcade_stream_cursor(this.id);
    for (let k = 0; k < this.count; k++) {
      const i = (cursor + k) % this.count;
      if (this.parts[i] || this.inflight.has(i)) continue;
      if (this.takeFromCore(i)) continue;
      let j = i;
      while (j + 1 < this.count && j + 1 - i < BATCH && !this.parts[j + 1] && !this.inflight.has(j + 1)
             && !this.M._rcade_stream_has(this.id, j + 1)) j++;
      return [i, j];
    }
    return null;
  }

  async worker() {
    let fails = 0;
    while (!this.stopped && this.fetched < benchAhead()) {
      const run = this.nextRun();
      if (!run) return;
      const [a, b] = run;
      for (let i = a; i <= b; i++) this.inflight.add(i);
      try {
        const start = a * CHUNK, end = Math.min(this.size, (b + 1) * CHUNK) - 1;
        const r = await fetch(this.url, { headers: { Range: `bytes=${start}-${end}` }, credentials: "same-origin" });
        if (r.status !== 206) throw new Error(`HTTP ${r.status}`);
        const buf = new Uint8Array(await r.arrayBuffer());
        for (let i = a; i <= b; i++) {
          const off = (i - a) * CHUNK;
          this.give(i, buf.slice(off, Math.min(buf.length, off + CHUNK)));
          this.fetched++;
        }
        fails = 0;
      } catch (e) {
        if (++fails > 5) { console.warn("disc stream: background download stopped", e); return; }
        await new Promise((r) => setTimeout(r, 1000 * fails));
      } finally {
        for (let i = a; i <= b; i++) this.inflight.delete(i);
      }
    }
  }

  finish() {
    const M = this.M;
    console.info(`disc stream: complete (${M._rcade_stream_waits(this.id)} core reads waited for the network, ` +
                 `${this.count - this.fetched} of ${this.count} pieces fetched by the core)`);
    romCache.put(this.url, new Blob(this.parts));
    this.parts = null;
  }
}
