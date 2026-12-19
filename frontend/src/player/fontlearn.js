/**
 * Learning a game's letters by itself, so nobody has to teach them.
 *
 * Two clues, used together:
 *  1. Shape: each tile of the game's font is compared with reference kana (the free Misaki
 *     8×8 font, kana_ref.json), allowing for a pixel of shift either way.
 *  2. Order: games store their font in the order of the kana table (あいうえお かきくけこ …),
 *     so the sheet is lined up against that order. A letter that looks only roughly like its
 *     reference is still placed right when its neighbors are sure. This is what tells
 *     へ from ヘ, or a bold game font from a thin one.
 * Punctuation isn't stored in any fixed order, so a mark is only named when it matches almost exactly.
 */
import REF from "./kana_ref.json";

const H = "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをん";
const K = "アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワヲン";
const ORDERS = [H, K, "ぁぃぅぇぉっゃゅょ", "ァィゥェォッャュョ", "0123456789",
  "がぎぐげござじずぜぞだぢづでどばびぶべぼ", "ぱぴぷぺぽ", "ガギグゲゴザジズゼゾダヂヅデドバビブベボ", "パピプペポ",
  // を and the small kana as the 8-bit character set (JIS X 0201) lays them out, and as Final Fantasy does
  "をぁぃぅぇぉゃゅょっ", "ヲァィゥェォャュョッ", "をっゃゅょ", "ヲッャュョ",
  "んをゃゅょっ", "ンヲャュョッ",            // ん before を (Cleopatra no Mahou)
  "ABCDEFGHIJKLMNOPQRSTUVWXYZ"];
const PUNCT = "ー、。「」!?・゛゜";
const VOICED = "かきくけこさしすせそたちつてとはひふへほカキクケコサシスセソタチツテトハヒフヘホうウ";
const SEMI = "はひふへほハヒフヘホ";

// tuned on two games' fonts (Famicom Tantei Club, Final Fantasy): see the commit that added this file
const T = 1.2, SKIP = 0.3, START = 2.0, CAP = 0.8, P_MAX = 0.5, P_GAP = 0.3;

const rowsOf = (bits) => Array.from({ length: 8 }, (_, r) => parseInt(bits.slice(r * 2, r * 2 + 2), 16));

/** A glyph's ink pixels, moved to the top-left of their bounding box, and its distance map. */
function shape(rows) {
  const p = [];
  for (let r = 0; r < 8; r++) for (let q = 0; q < 8; q++) if (rows[r] & (0x80 >> q)) p.push(r, q);
  let r0 = 8, q0 = 8;
  for (let i = 0; i < p.length; i += 2) { r0 = Math.min(r0, p[i]); q0 = Math.min(q0, p[i + 1]); }
  for (let i = 0; i < p.length; i += 2) { p[i] -= r0; p[i + 1] -= q0; }
  const d = new Uint8Array(144);           // 12×12, the glyph at (2, 2): squared distance to the nearest ink
  for (let y = 0; y < 12; y++) for (let x = 0; x < 12; x++) {
    let m = 99;
    for (let i = 0; i < p.length; i += 2) { const dy = y - 2 - p[i], dx = x - 2 - p[i + 1]; m = Math.min(m, dy * dy + dx * dx); }
    d[y * 12 + x] = m;
  }
  return { p, d };
}

function chamfer(p, dy, dx, d) {
  let s = 0;
  for (let i = 0; i < p.length; i += 2) {
    const y = p[i] + dy + 2, x = p[i + 1] + dx + 2;
    if (y < 0 || y > 11 || x < 0 || x > 11) return Infinity;
    s += Math.min(d[y * 12 + x], 9);
  }
  return s / (p.length / 2);
}

/** How unlike two glyphs are (0 = the same), allowing a pixel of shift. */
function distance(a, b) {
  let best = Infinity;
  for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++)
    best = Math.min(best, chamfer(a.p, dy, dx, b.d) + chamfer(b.p, -dy, -dx, a.d));
  return best;
}

let refs = null;
function references() {
  if (refs) return refs;
  refs = REF.glyphs.map(([c, bits]) => ({ c, ...shape(rowsOf(bits)) }));
  return refs;
}

/** cost[c]: how unlike the tile is each reference character (remembered per shape). */
const known = new Map();
export function costs(rows, bits) {
  if (bits && known.has(bits)) return known.get(bits);
  const s = shape(rows), out = Object.create(null);
  if (bits) { if (known.size > 4000) known.clear(); known.set(bits, out); }
  for (const r of references()) { const v = distance(s, r); if (!(out[r.c] <= v)) out[r.c] = v; }
  return out;
}

const FLAT = [];
ORDERS.forEach((o, si) => [...o].forEach((c, pi) => FLAT.push({ si, pi, c })));
const LATIN = FLAT.filter((f) => /^[0-9A-Z]$/.test(f.c));

/** The best labeling of the sheet that follows the kana order (dynamic programming over runs). */
function align(S, only) {
  const F = only || FLAT, N = S.length, M = F.length, NEG = -1e18;
  const best = Array.from({ length: N }, () => new Float64Array(M).fill(NEG));
  const back = Array.from({ length: N }, () => new Int32Array(M).fill(-1));
  const tot = new Float64Array(N), totb = new Int32Array(N).fill(-1);
  for (let i = 0; i < N; i++) {
    const prev = i ? tot[i - 1] : 0;
    const runV = new Float64Array(ORDERS.length).fill(NEG), runM = new Int32Array(ORDERS.length).fill(-1);
    let mb = -1;
    for (let m = 0; m < M; m++) {
      const { si, pi, c } = F[m];
      const gain = Math.max(T - (S[i][c] ?? 9), -CAP);
      let v = prev - START, b = -1;
      if (runM[si] >= 0) { const cv = runV[si] - SKIP * (pi - 1); if (cv > v) { v = cv; b = runM[si]; } }
      best[i][m] = v + gain;
      back[i][m] = b;
      if (mb < 0 || best[i][m] > best[i][mb]) mb = m;
      if (i && best[i - 1][m] > NEG / 2) {
        const rv = best[i - 1][m] + SKIP * pi;
        if (rv > runV[si]) { runV[si] = rv; runM[si] = m; }
      }
    }
    if (best[i][mb] > prev) { tot[i] = best[i][mb]; totb[i] = mb; } else { tot[i] = prev; totb[i] = -1; }
  }
  const out = new Array(N).fill(null);
  let i = N - 1, m = totb[N - 1];
  while (i >= 0) {
    if (m < 0) { i--; m = i >= 0 ? totb[i] : -1; continue; }
    out[i] = F[m].c;
    const b = back[i][m];
    i--;
    m = b >= 0 ? b : i >= 0 ? totb[i] : -1;
  }
  return out;
}

/**
 * sheet: the game's font as fontSheet() lists it ({ key, bits, char }), in memory order.
 * Returns { key: character } for the tiles nobody taught that it could name.
 */
export function learnFont(sheet) {
  // jumbled kana (only the current text's letters, as they came): only runs of digits and A-Z can be trusted
  const only = jumbled(sheet) ? LATIN : null;
  const S = sheet.map((t) => {
    if (t.char === undefined) return costs(rowsOf(t.bits), t.bits);
    const sure = Object.create(null);           // taught: certain
    if (t.char) sure[t.char] = 0;
    return sure;
  });
  const out = align(S, only);
  // a letter used twice: the closer match keeps it
  const at = new Map();
  out.forEach((c, i) => {
    if (!c) return;
    const j = at.get(c);
    if (j === undefined) at.set(c, i);
    else if (S[i][c] < S[j][c]) { out[j] = null; at.set(c, i); } else out[i] = null;
  });
  // punctuation: only once a real kana font was found, only a near-exact match, once, and never
  // a line or dot reaching across the tile (that's a window's border, drawn tile after tile)
  const kana = out.filter((c) => c && /[\u3041-\u30f6]/.test(c)).length;
  if (kana >= 20) sheet.forEach((t, i) => {
    if (out[i] || t.char !== undefined) return;
    const s = S[i], [a, b] = Object.keys(s).sort((x, y) => s[x] - s[y]);
    if (!PUNCT.includes(a) || s[a] > P_MAX || s[b] - s[a] < P_GAP || at.has(a) || edgeToEdge(rowsOf(t.bits))) return;
    out[i] = a;
    at.set(a, i);
  });
  const found = {};
  sheet.forEach((t, i) => { if (out[i] && t.char === undefined) found[t.key] = out[i]; });
  return found;
}

/** Work out the shapes ahead of learnFont a few at a time, between frames, so it never stutters. */
export async function prepare(sheet) {
  let n = 0;
  for (const t of sheet) {
    if (t.char !== undefined || known.has(t.bits)) continue;
    costs(rowsOf(t.bits), t.bits);
    if (++n % 12 === 0) await new Promise((ok) => setTimeout(ok, 0));
  }
}

/**
 * Small dots no one named, from where they sit right after a letter: low in the row, a full
 * stop (。) before a gap or the end of the line, a comma (、) inside it; in the middle, ・.
 * cells: [{ key, rows, left (character before it), right (character after it, " " or undefined) }]
 */
export function learnDots(cells) {
  const vote = new Map();
  for (const { key, rows, left, right } of cells) {
    let ink = 0, top = 8, bottom = -1;
    rows.forEach((r, i) => { if (r) { top = Math.min(top, i); bottom = i; } for (let v = r; v; v &= v - 1) ink++; });
    const kata = (c) => c && /[\u30a1-\u30ff]/.test(c);
    const cols = rows.reduce((m, r) => m | r, 0);
    if (bottom - top >= 5 && popcount8(cols) <= 2 && rows[bottom] && !rows[bottom - 1]) {      // a stroke over a dot
      const v = vote.get(key) || {};
      v["!"] = (v["!"] || 0) + 2;
      vote.set(key, v);
      continue;
    }
    if (ink > 9 && !edgeToEdge(rows)) {                // bigger: ? or !, or a letter of another alphabet (50G), if it clearly looks like one
      const cost = costs(rows, rows.map((r) => r.toString(16).padStart(2, "0")).join(""));
      const m = ["?", "!"].sort((a, b) => cost[a] - cost[b])[0];
      const [a, b] = Object.keys(cost).sort((x, y) => cost[x] - cost[y]);
      const pick = cost[m] <= 1.0 && Object.values(cost).filter((v) => v < cost[m]).length <= 3 ? m
        : /^[A-Z0-9]$/.test(a) && cost[a] <= 0.7 && cost[b] - cost[a] >= 0.25 ? a : null;
      if (pick) {
        const v = vote.get(key) || {};
        v[pick] = (v[pick] || 0) + 1;
        vote.set(key, v);
      }
      continue;
    }
    if (!left || !/[\u3041-\u30ff0-9A-Za-z]/.test(left)) continue;   // the small dots: only right after a letter
    if (ink < 1 || bottom - top > 3 || edgeToEdge(rows)) continue;
    const c = kata(left) && kata(right) ? "・"                       // ロード・セーブ
      : top >= 4 ? (!right || !/[\u3041-\u30ff0-9A-Za-z]/.test(right) ? "。" : "、") : top >= 2 && bottom <= 5 ? "・" : null;
    if (!c) continue;
    const v = vote.get(key) || {};
    v[c] = (v[c] || 0) + (c === "。" ? 2 : 1);   // one tile for both: a sentence end counts more (a comma for a full stop runs sentences together)
    vote.set(key, v);
  }
  const found = {};
  for (const [k, v] of vote) found[k] = Object.keys(v).sort((a, b) => v[b] - v[a])[0];
  return found;
}

/**
 * Letters already known that sit in no kana order: a game's graphics memory holding only the
 * letters of the current text, as they came. Its order says nothing, so nothing is named from it.
 */
function jumbled(sheet) {
  const pos = new Map();
  ORDERS.forEach((o, si) => [...o].forEach((c, pi) => { if (!pos.has(c)) pos.set(c, [si, pi]); }));
  const known = sheet.map((t) => pos.get(t.char)).filter(Boolean);
  if (known.length < 8) return false;
  let up = 0;
  for (let i = 1; i < known.length; i++) if (known[i][0] === known[i - 1][0] && known[i][1] > known[i - 1][1]) up++;
  return up < (known.length - 1) * 0.5;
}

/**
 * Voicing marks (゛゜), from where they sit: a small tile nobody named, right above a letter
 * that can take one. A ring is ゜ (only over the は row), anything else ゛.
 * cells: [{ rows (8 bit masks), below (the character under it) }]
 */
export function learnMarks(cells) {
  const vote = new Map();
  for (const { key, rows, below } of cells) {
    if (!VOICED.includes(below)) continue;
    let ink = 0;
    for (const r of rows) for (let v = r; v; v &= v - 1) ink++;
    if (ink < 2 || ink > 14) continue;
    const c = SEMI.includes(below) && hasHole(rows) ? "゜" : "゛";
    const v = vote.get(key) || { "゛": 0, "゜": 0 };
    v[c]++;
    vote.set(key, v);
  }
  const found = {};
  for (const [k, v] of vote) found[k] = v["゜"] > v["゛"] ? "゜" : "゛";
  return found;
}

function popcount8(v) { let n = 0; for (; v; v &= v - 1) n++; return n; }

function edgeToEdge(rows) {
  const cols = rows.reduce((m, r) => m | r, 0);
  // across: ink at both sides; down: one column inked all the way (a ? reaches top and bottom, but not in one column)
  return (cols & 0x80 && cols & 0x01) || rows.reduce((a, r) => a & r, 0xff) !== 0;
}

function hasHole(rows) {
  const seen = new Uint8Array(64), stack = [];
  const empty = (r, q) => !(rows[r] & (0x80 >> q));
  for (let r = 0; r < 8; r++) for (let q = 0; q < 8; q++)
    if ((r === 0 || q === 0 || r === 7 || q === 7) && empty(r, q)) { seen[r * 8 + q] = 1; stack.push(r, q); }
  while (stack.length) {
    const q = stack.pop(), r = stack.pop();
    for (const [dr, dq] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
      const y = r + dr, x = q + dq;
      if (y < 0 || y > 7 || x < 0 || x > 7 || seen[y * 8 + x] || !empty(y, x)) continue;
      seen[y * 8 + x] = 1;
      stack.push(y, x);
    }
  }
  for (let r = 0; r < 8; r++) for (let q = 0; q < 8; q++) if (empty(r, q) && !seen[r * 8 + q]) return true;
  return false;
}
