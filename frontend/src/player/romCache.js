// Keeps downloaded game files on this device, so a game only downloads once.
//
// EmulatorJS's own cache stores only a game's main file, and only under 1 GB,
// so big discs and every extra disc of a multi-disc game downloaded again on
// every start. This stores each file (any size) in IndexedDB as a Blob, which
// browsers keep on disk rather than in memory. A file is reused only while the
// server still reports the same size and date for it; the least recently
// played games make room when the cache is full.

const DB = "rcade-games";
const MIN_SIZE = 1 << 20;            // small files (playlists, cue sheets) aren't worth it
const MAX_TOTAL = 40 * 2 ** 30;      // never more than 40 GB…
const QUOTA_SHARE = 0.6;             // …or 60% of what the browser allows this site

let dbp = null;
function open() {
  if (!dbp) {
    dbp = new Promise((resolve, reject) => {
      const req = indexedDB.open(DB, 1);
      req.onupgradeneeded = () => {
        req.result.createObjectStore("files");   // key → Blob
        req.result.createObjectStore("meta");    // key → { tag, size, used }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    }).catch((e) => { dbp = null; throw e; });
  }
  return dbp;
}

function run(stores, mode, fn) {
  return open().then((db) => new Promise((resolve, reject) => {
    const tx = db.transaction(stores, mode);
    let out;
    Promise.resolve(fn(tx)).then((v) => { out = v; });
    tx.oncomplete = () => resolve(out);
    tx.onerror = tx.onabort = () => reject(tx.error);
  }));
}
const req = (r) => new Promise((resolve, reject) => { r.onsuccess = () => resolve(r.result); r.onerror = () => reject(r.error); });

/** Is this a game file we should keep? Our own ROM and disc URLs only. */
export const cacheable = (url) => typeof url === "string" && /^\/api\/games\/\d+\/(rom|file)\//.test(url);

/** The server's description of the file now: size and date (a HEAD request). */
export async function tagOf(url) {
  const r = await fetch(url, { method: "HEAD", credentials: "same-origin" });
  if (!r.ok) return null;
  const size = Number(r.headers.get("content-length") || 0);
  return { size, tag: `${size}|${r.headers.get("last-modified") || ""}|${r.headers.get("etag") || ""}` };
}

/** The stored file, if it is still current; else null. */
export async function get(url) {
  try {
    const now = await tagOf(url);
    if (!now || now.size < MIN_SIZE) return null;
    const hit = await run(["files", "meta"], "readwrite", async (tx) => {
      const meta = await req(tx.objectStore("meta").get(url));
      if (!meta || meta.tag !== now.tag) return null;
      const blob = await req(tx.objectStore("files").get(url));
      if (!blob || blob.size !== now.size) return null;
      tx.objectStore("meta").put({ ...meta, used: Date.now() }, url);
      return blob;
    });
    return hit ? { data: await hit.arrayBuffer(), size: now.size } : null;
  } catch (e) {
    console.warn("game cache:", e);
    return null;
  }
}

/** Store a downloaded file (in the background; failures only cost a re-download). */
export async function put(url, data) {
  if (window.__rcadeNoKeep) return;     // the device benchmark keeps nothing
  try {
    const size = data instanceof Blob ? data.size : data.byteLength;
    if (size < MIN_SIZE) return;
    const now = await tagOf(url);
    if (!now || now.size !== size) return;
    navigator.storage?.persist?.().catch(() => {});
    await makeRoom(url, size);
    const blob = data instanceof Blob ? data : new Blob([data]);
    await run(["files", "meta"], "readwrite", (tx) => {
      tx.objectStore("files").put(blob, url);
      tx.objectStore("meta").put({ tag: now.tag, size, used: Date.now() }, url);
    });
  } catch (e) {
    console.warn("game cache: not stored", e);
  }
}

/** Drop the least recently played files until `size` more bytes fit. */
async function makeRoom(url, size) {
  const est = await navigator.storage?.estimate?.().catch(() => null);
  const budget = Math.min(MAX_TOTAL, est?.quota ? est.quota * QUOTA_SHARE : MAX_TOTAL);
  await run(["files", "meta"], "readwrite", async (tx) => {
    const meta = tx.objectStore("meta");
    const keys = await req(meta.getAllKeys());
    const vals = await req(meta.getAll());
    const items = keys.map((k, i) => ({ k, ...vals[i] })).filter((x) => x.k !== url).sort((a, b) => a.used - b.used);
    let total = items.reduce((n, x) => n + (x.size || 0), 0);
    for (const x of items) {
      if (total + size <= budget) break;
      meta.delete(x.k);
      tx.objectStore("files").delete(x.k);
      total -= x.size || 0;
    }
  });
}

/** Total stored, in bytes (for Settings). */
export async function usage() {
  try {
    const vals = await run(["meta"], "readonly", (tx) => req(tx.objectStore("meta").getAll()));
    return { bytes: vals.reduce((n, x) => n + (x.size || 0), 0), files: vals.length };
  } catch {
    return { bytes: 0, files: 0 };
  }
}

/** Forget every stored game file. */
export async function clear() {
  await run(["files", "meta"], "readwrite", (tx) => { tx.objectStore("files").clear(); tx.objectStore("meta").clear(); });
}

/** EmulatorJS's own copy (main files under 1 GB) would duplicate ours: drop it once. */
export function dropOldEjsCache() {
  try {
    if (localStorage.getItem("rcade.ejsRomCacheDropped")) return;
    indexedDB.deleteDatabase("EmulatorJS-roms");
    localStorage.setItem("rcade.ejsRomCacheDropped", "1");
  } catch {}
}
