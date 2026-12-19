// A small pixel font for English drawn into a game's own picture (live
// translation). Our own (GPL-3, part of RcadeStation). Capitals are 6 pixels
// tall, descenders reach 2 below; every letter is only as wide as it needs to
// be, with one pixel between letters, the way fan translations fit English
// into Japanese text boxes.

const G = {
  A: ".##.|#..#|#..#|####|#..#|#..#", B: "###.|#..#|###.|#..#|#..#|###.", C: ".###|#...|#...|#...|#...|.###",
  D: "###.|#..#|#..#|#..#|#..#|###.", E: "####|#...|###.|#...|#...|####", F: "####|#...|###.|#...|#...|#...",
  G: ".###|#...|#...|#.##|#..#|.###", H: "#..#|#..#|####|#..#|#..#|#..#", I: "###|.#.|.#.|.#.|.#.|###",
  J: "..##|...#|...#|...#|#..#|.##.", K: "#..#|#.#.|##..|#.#.|#..#|#..#", L: "#...|#...|#...|#...|#...|####",
  M: "#...#|##.##|#.#.#|#...#|#...#|#...#", N: "#..#|##.#|#.##|#..#|#..#|#..#", O: ".##.|#..#|#..#|#..#|#..#|.##.",
  P: "###.|#..#|#..#|###.|#...|#...", Q: ".##.|#..#|#..#|#..#|#.#.|.#.#", R: "###.|#..#|#..#|###.|#.#.|#..#",
  S: ".###|#...|.##.|...#|...#|###.", T: "#####|..#..|..#..|..#..|..#..|..#..", U: "#..#|#..#|#..#|#..#|#..#|.##.",
  V: "#...#|#...#|#...#|.#.#.|.#.#.|..#..", W: "#...#|#...#|#...#|#.#.#|##.##|#...#", X: "#..#|#..#|.##.|.##.|#..#|#..#",
  Y: "#...#|#...#|.#.#.|..#..|..#..|..#..", Z: "####|...#|..#.|.#..|#...|####",
  a: "....|....|.###|#..#|#..#|.###", b: "#...|#...|###.|#..#|#..#|###.", c: "...|...|.##|#..|#..|.##",
  d: "...#|...#|.###|#..#|#..#|.###", e: "....|....|.##.|####|#...|.###", f: ".##|#..|###|#..|#..|#..",
  g: "....|....|.###|#..#|#..#|.###|...#|.##.", h: "#...|#...|###.|#..#|#..#|#..#", i: "#|.|#|#|#|#",
  j: ".#|..|.#|.#|.#|.#|.#|#.", k: "#..|#..|#.#|##.|#.#|#.#", l: "#|#|#|#|#|#",
  m: ".....|.....|####.|#.#.#|#.#.#|#.#.#", n: "....|....|###.|#..#|#..#|#..#", o: "....|....|.##.|#..#|#..#|.##.",
  p: "....|....|###.|#..#|#..#|###.|#...|#...", q: "....|....|.###|#..#|#..#|.###|...#|...#", r: "...|...|#.#|##.|#..|#..",
  s: "...|...|.##|##.|..#|##.", t: ".#.|.#.|###|.#.|.#.|..#", u: "....|....|#..#|#..#|#..#|.###",
  v: "...|...|#.#|#.#|#.#|.#.", w: ".....|.....|#...#|#.#.#|#.#.#|.#.#.", x: "...|...|#.#|.#.|.#.|#.#",
  y: "....|....|#..#|#..#|#..#|.###|...#|.##.", z: "....|....|####|..#.|.#..|####",
  0: ".##.|#..#|#.##|##.#|#..#|.##.", 1: ".#.|##.|.#.|.#.|.#.|###", 2: ".##.|#..#|..#.|.#..|#...|####",
  3: "###.|...#|.##.|...#|...#|###.", 4: "#..#|#..#|####|...#|...#|...#", 5: "####|#...|###.|...#|...#|###.",
  6: ".##.|#...|###.|#..#|#..#|.##.", 7: "####|...#|..#.|.#..|.#..|.#..", 8: ".##.|#..#|.##.|#..#|#..#|.##.",
  9: ".##.|#..#|#..#|.###|...#|.##.",
  ".": ".|.|.|.|.|#", ",": "..|..|..|..|..|.#|#.", "!": "#|#|#|#|.|#", "?": ".##.|#..#|..#.|.#..|....|.#..",
  "'": "#|#", '"': "#.#|#.#", "-": "...|...|...|###", ":": ".|.|#|.|.|#", ";": "..|..|.#|..|..|.#|#.",
  "(": ".#|#.|#.|#.|#.|.#", ")": "#.|.#|.#|.#|.#|#.", "/": "...#|..#.|..#.|.#..|.#..|#...", "&": ".#..|#.#.|.#..|#.##|#..#|.##.",
  "+": "...|...|.#.|###|.#.", "*": "...|#.#|.#.|#.#", "%": "#..#|...#|..#.|.#..|#...|#..#", "#": ".#.#.|#####|.#.#.|#####|.#.#.",
  "=": "...|...|###|...|###", "<": "..#|.#.|#..|.#.|..#", ">": "#..|.#.|..#|.#.|#..", "~": "....|.#.#|#.#.",
  "[": "##|#.|#.|#.|#.|##", "]": "##|.#|.#|.#|.#|##", "_": "....|....|....|....|....|....|####", "$": ".###|#.#.|.##.|..##|#.#.|###.",
  "♪": "..##|..#.|..#.|.##.|###.|.#..",
};

// each glyph: width and one bit mask per row (bit 0 = leftmost column)
const FONT = {};
for (const [ch, rows] of Object.entries(G)) {
  const r = rows.split("|"), w = Math.max(...r.map((x) => x.length));
  FONT[ch] = { w, rows: r.map((x) => [...x].reduce((m, c, i) => (c === "#" ? m | (1 << i) : m), 0)) };
}
const SPACE = 3, GAP = 1;
export const LINE = 9;              // one line of text, in NES pixels (8 tall + 1 apart)

const ASCII = { "’": "'", "‘": "'", "“": '"', "”": '"', "—": "-", "–": "-", "…": "...", "é": "e", "è": "e", "ö": "o", "ü": "u", "×": "x", "・": "-", "　": " " };
const plain = (s) => [...s.normalize("NFKC")].map((c) => ASCII[c] ?? c).join("");

/** Width of a piece of text in pixels. */
export function measure(word) {
  let w = 0;
  for (const c of word) w += (c === " " ? SPACE : FONT[c]?.w ?? FONT["?"].w) + GAP;
  return Math.max(0, w - GAP);
}

/** Break text into lines no wider than `width` pixels. Long words are cut. */
export function wrap(text, width) {
  const lines = [];
  let line = "";
  for (let word of plain(text).split(/\s+/).filter(Boolean)) {
    while (measure(word) > width) {             // one word wider than the box
      let n = word.length;
      while (n > 1 && measure(word.slice(0, n)) > width) n--;
      if (line) { lines.push(line); line = ""; }
      lines.push(word.slice(0, n));
      word = word.slice(n);
    }
    const next = line ? line + " " + word : word;
    if (measure(next) <= width) line = next;
    else { if (line) lines.push(line); line = word; }
  }
  if (line) lines.push(line);
  return lines;
}

/**
 * Pour text into lines of different widths (widths[i] for line i), in order.
 * Returns the lines, and whether all of it fitted.
 */
export function flow(text, widths) {
  const words = plain(text).split(/\s+/).filter(Boolean), lines = [];
  let n = 0;
  for (const width of widths) {
    if (n >= words.length) break;
    let line = "";
    while (n < words.length) {
      const next = line ? line + " " + words[n] : words[n];
      if (measure(next) <= width) { line = next; n++; continue; }
      if (!line) {                                   // one word wider than the line: cut it
        let k = words[n].length;
        while (k > 1 && measure(words[n].slice(0, k)) > width) k--;
        line = words[n].slice(0, k);
        words[n] = words[n].slice(k);
      }
      break;
    }
    lines.push(line);
  }
  return { lines, fits: n >= words.length };
}

/** Draw one line at (x, y) (top of the capitals) into RGBA pixels of a w-wide image. */
export function drawLine(px, w, h, text, x, y, rgba) {
  for (const c of text) {
    if (c === " ") { x += SPACE + GAP; continue; }
    const g = FONT[c] || FONT["?"];
    for (let r = 0; r < g.rows.length; r++) {
      const yy = y + r;
      if (yy < 0 || yy >= h) continue;
      for (let i = 0, m = g.rows[r]; m; i++, m >>= 1) {
        if (!(m & 1)) continue;
        const xx = x + i;
        if (xx >= 0 && xx < w) px[yy * w + xx] = rgba;
      }
    }
    x += g.w + GAP;
  }
}
