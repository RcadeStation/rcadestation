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

import * as romCache from "./romCache.js";

const CHUNK = 1 << 20;          // pieces of 1 MB
const BATCH = 2;                // background requests fetch 2 pieces at a time
const PARALLEL = 2;             // in flight: little queued ahead of a read the game is waiting on
const MIN_STREAM = 24 << 20;    // smaller files simply download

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
    this.stopped = false;
    this.onprogress = null;
  }

  /** Copy `n` bytes at `pos` into `dest` (a Uint8Array) at `off`. Synchronous. */
  readInto(dest, off, pos, n) {
    if (!this.started) this.start();    // a disc nobody reads (disc 3 of 4) never downloads
    let done = 0;
    while (done < n) {
      const at = pos + done;
      const i = Math.floor(at / CHUNK);
      const c = this.chunks[i] || this.fetchNow(i);
      const from = at - i * CHUNK;
      const len = Math.min(n - done, c.length - from);
      if (len <= 0) break;
      dest.set(c.subarray(from, from + len), off + done);
      done += len;
    }
    this.cursor = Math.floor((pos + n) / CHUNK);
    return done;
  }

  /** A piece the game needs right now: a synchronous request (the game waits for it). */
  fetchNow(i) {
    this.waits++;
    const start = i * CHUNK, end = Math.min(this.size, start + CHUNK) - 1;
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
    for (let k = 0; k < len; k++) u[k] = s.charCodeAt(skip + k) & 0xff;
    this.store(i, u);
    return u;
  }

  store(i, data) {
    if (this.chunks[i]) return;
    this.chunks[i] = data;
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
    const worker = async () => {
      let fails = 0;
      while (!this.stopped) {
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
    while (!this.stopped) {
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
