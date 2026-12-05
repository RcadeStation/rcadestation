// PSP memory-stick saves. PPSSPP keeps a game's saves as folders on its
// memory stick, named after the game's disc ID (SAVEDATA/ULUS10105DATA00,
// ...), not as one battery file. To keep them on the server like every
// other system's save, the game's folders travel as one packed file:
//   "RCPK1\n", u32 (little-endian) length of a JSON list of [path, size],
//   then the files' bytes in that order. Paths are relative to /data/saves.

const MAGIC = "RCPK1\n";
const ROOT = "/data/saves";
const SAVEDATA = "PPSSPP/PSP/SAVEDATA";
export const PACK_EXT = ".rcpack";

export const packName = (discId) => `${SAVEDATA}/${discId}${PACK_EXT}`;

function walk(FS, rel, out) {
  let names;
  try { names = FS.readdir(`${ROOT}/${rel}`); } catch { return; }
  for (const n of names.sort()) {
    if (n === "." || n === "..") continue;
    const p = `${rel}/${n}`;
    const st = FS.stat(`${ROOT}/${p}`);
    if (FS.isDir(st.mode)) walk(FS, p, out);
    else out.push(p);
  }
}

/** The game's save folders, packed; null when it has none yet. */
export function packSaves(FS, discId) {
  let dirs;
  try { dirs = FS.readdir(`${ROOT}/${SAVEDATA}`); } catch { return null; }
  const files = [];
  for (const d of dirs.sort()) {
    if (!d.startsWith(discId) || d.endsWith(PACK_EXT)) continue;
    walk(FS, `${SAVEDATA}/${d}`, files);
  }
  if (!files.length) return null;
  const blobs = files.map((p) => FS.readFile(`${ROOT}/${p}`));
  const head = new TextEncoder().encode(JSON.stringify(files.map((p, i) => [p, blobs[i].length])));
  const magic = new TextEncoder().encode(MAGIC);
  const out = new Uint8Array(magic.length + 4 + head.length + blobs.reduce((a, b) => a + b.length, 0));
  out.set(magic, 0);
  new DataView(out.buffer).setUint32(magic.length, head.length, true);
  let o = magic.length + 4;
  out.set(head, o); o += head.length;
  for (const b of blobs) { out.set(b, o); o += b.length; }
  return out;
}

/** Write a packed save's folders onto the memory stick (before the game boots). */
export function unpackSaves(FS, bytes) {
  const magic = new TextEncoder().encode(MAGIC);
  if (bytes.length < magic.length + 4 || new TextDecoder().decode(bytes.subarray(0, magic.length)) !== MAGIC) {
    throw new Error("not a packed PSP save");
  }
  const n = new DataView(bytes.buffer, bytes.byteOffset).getUint32(magic.length, true);
  let o = magic.length + 4;
  const list = JSON.parse(new TextDecoder().decode(bytes.subarray(o, o + n)));
  o += n;
  for (const [p, size] of list) {
    if (typeof p !== "string" || !p.startsWith(SAVEDATA + "/") || p.split("/").includes("..")) { o += size; continue; }
    let cur = ROOT;
    for (const part of p.split("/").slice(0, -1)) {
      cur += "/" + part;
      try { FS.mkdir(cur); } catch {}
    }
    FS.writeFile(`${ROOT}/${p}`, bytes.subarray(o, o + size));
    o += size;
  }
}
