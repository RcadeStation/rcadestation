// Live translation for NES and Famicom Disk games: our own (GPL-3, part of RcadeStation).
//
// The text is read exactly, not guessed from a picture: our FCEUmm build hands
// over which tile artwork every background cell shows (see r3d.js), and the
// game's letter table says which artwork is which character. Many Famicom
// games put the voicing marks (゛ ゜) on the row above a letter: those are
// joined to the letter below them.
//
// A box of text counts as finished once it has stopped changing for a moment
// (games type their text out letter by letter). It is then translated (once per
// game on the server, so mostly instantly) and the English is drawn in a small
// pixel font into the same box, in the box's own colors, over the game's
// picture. Nothing is ever written to the game: netplay, rewind and states are
// unaffected.

import { W, H, COLS, OFF, useCapture } from "./r3d.js";
import { LINE, wrap, flow, drawLine } from "./pixelfont.js";
import { learnFont, learnMarks, learnDots, prepare } from "./fontlearn.js";
import { nameReadings, cleanReading } from "./ocrname.js";

const RELEARN_MS = 30000;          // a tile still unknown is looked for in the game's font again after this
const PAGE_MS = 4000;                    // English too long for its window: a page this long, then the next

const MARKS = { "゛": "゙", "゜": "゚" };
const SETTLE = 45;        // frames a box must stay the same before it's translated (games pause at commas)
const MIN_CHARS = 2;      // fewer letters than this in a window: not text (a stray match)
const DECO = /^[ー\-－=＝・…*＊#＃ \ufffd]*$/;   // dividers and borders made of letters

const hex = (h) => (h >>> 0).toString(16);

// a row of a name-entry letter picker: letters in the order of the kana table (あいうえお かきくけこ)
const ORDERS = ["あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをん",
  "アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワヲン",
  "がぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽ", "ガギグゲゴザジズゼゾダヂヅデドバビブベボパピプペポ",
  "やゆよわん", "ヤユヨワン"];      // (a table without を: Final Fantasy's や ゆ よ わ ん ー ! ? …)
// a row of a letter picker's letters one by one with a space between (the table's last row, its
// marks and symbols: ゛ ゜ ー ! ?): with a picker in the window, not text either
const spacedLetters = (text) => /^\S( \S)+$/.test(text.trim());
function pickerRow(text) {
  const t = [...text.replace(/[ \ufffd]/g, "")];
  let inRuns = 0, run = 1;
  for (let i = 1; i <= t.length; i++) {
    const next = i < t.length && ORDERS.some((o) => { const j = o.indexOf(t[i - 1]); return j >= 0 && o[j + 1] === t[i]; });
    if (next) run++;
    else { if (run >= 3) inRuns += run; run = 1; }
  }
  return inRuns >= 4;
}
const SMALL_INK = 10;     // ink pixels of a dot or a mark

// the core's fingerprint of a tile's 16 bytes (r3d_hash in cores/patches/fceumm.py); u32 at a 16-byte boundary
function tileHash(u32, i) {
  let h = 0x9e3779b9;
  for (let k = 0; k < 4; k++) { h = Math.imul((h ^ u32[i + k]) >>> 0, 0x85ebca6b) >>> 0; h = (h ^ (h >>> 15)) >>> 0; }
  return h || 1;
}

export class NesText {
  /**
   * @param {object} Module  the running core
   * @param {HTMLCanvasElement} canvas  laid exactly over the game's picture
   * @param {object} o  { table: {tiles}, translate: (text) => Promise<string>, crop: [x0, y0, x1, y1], onChange }
   */
  constructor(Module, canvas, o = {}) {
    this.report = o.report || null;   // report(reason, png, detail): a box left untranslated (textlog.py)
    this.M = Module;
    this.canvas = canvas;
    this.crop = o.crop || [0, 8, 256, 232];
    this.translate = o.translate;
    this.onChange = o.onChange || (() => {});
    this.setTable(o.table);
    this.ocrAsked = new Set();       // lines already sent to the OCR
    this.spriteText = new Map();     // text drawn with sprites, read by the OCR: its hash → { rect, text }
    this.ocrText = new Map();        // a line's tiles (in order) → the line as the OCR read it, for a line some tile of which it couldn't name
    this.done = new Map();       // Japanese -> English (or null while asked, or { error })
    this.boxes = new Map();      // "x,y" of a box -> { text, still, shown }
    this.blocks = [];
    this.caption = "";
    this.lastFrame = -1;
    this.empty = new Map();
    this.release = useCapture(Module);
    this.ptr = Module._rcade3d_ptr();
    this.palPtr = Module._rcade3d_palette();
    const [x0, y0, x1, y1] = this.crop;
    canvas.width = x1 - x0;
    canvas.height = y1 - y0;
    this.ctx = canvas.getContext("2d");
    this.img = this.ctx.createImageData(canvas.width, canvas.height);
    this.px = new Uint32Array(this.img.data.buffer);
    this.cells = new Int32Array(H * COLS * 3);   // per row top: x, hash, palette
    // our core draws the English into the picture itself, before shaders (a CRT) see it;
    // an older core gets it drawn on the canvas instead
    this.layer = typeof Module._rcadetext_ptr === "function";
    if (this.layer) { Module._rcadetext_enable(1); this.lptr = Module._rcadetext_ptr(); }
    const tick = () => { if (this.dead) return; this.raf = requestAnimationFrame(tick); this.tick(); };
    this.raf = requestAnimationFrame(tick);
  }

  destroy() {
    this.dead = true;
    cancelAnimationFrame(this.raf);
    clearInterval(this.pager);
    this.release();
    if (this.layer) try { this.M._rcadetext_enable(0); } catch {}
    this.ctx?.clearRect(0, 0, this.canvas.width, this.canvas.height);
  }

  /** The game's letters: { tiles: { "artwork fingerprint (hex)": "あ" } } */
  setTable(table) {
    this.tbl = new Map();
    this.pickerFound = {};
    for (const [k, v] of Object.entries(table?.tiles || {})) this.tbl.set(parseInt(k, 16) >>> 0, v);
    // letters a player learned that nobody checked: each line they're in is read by the OCR once,
    // which may rename them (ocrname.js). Checked ones stay checked while the game runs.
    this.checked ||= new Set();
    this.unsure = new Set((table?.auto || []).map((k) => parseInt(k, 16) >>> 0).filter((h) => !this.checked.has(h)));
    this.boxes?.clear();
  }

  views() {
    const buf = this.M.HEAPU8.buffer, p = this.ptr;
    if (this.buf !== buf) {
      this.buf = buf;
      this.vFrame = new Uint32Array(buf, p, 1);
      this.vLine = new Uint8Array(buf, p + OFF.line, H * 4);
      this.vCell = new Uint32Array(buf, p + OFF.cell, H * COLS * 2);
      this.vBg = new Uint8Array(buf, p + OFF.bg, W * H);
      this.vSp = new Uint8Array(buf, p + OFF.sp, W * H);
      this.vPal = new Uint32Array(buf, this.palPtr, 1024);
    }
  }

  tick() {
    this.views();
    const f = this.vFrame[0];
    if (f === this.lastFrame) return;
    this.lastFrame = f;
    this.grid();
    const had = this.unknown;
    this.blocks = this.read();
    if (!had !== !this.unknown) this.onChange();     // some letters weren't taught: the player says so
    this.follow();
    this.draw();
  }

  // ------------------------------------------------------------ reading
  /** Every background cell whose top line is on screen: tiles[y * 32 + x / 8] (x, y on the 8-pixel grid of each row). */
  grid() {
    const { vCell } = this;
    const at = this.at ||= new Map();
    at.clear();
    const rows = this.rows ||= [];
    rows.length = 0;
    for (let y = 0; y < H - 7; y++) {
      let row = null;
      for (let c = 0; c < COLS; c++) {
        const i = (y * COLS + c) * 2, h = vCell[i], info = vCell[i + 1];
        if (!h || ((info >>> 12) & 7) !== 0) continue;       // not the tile's top line
        const x = c * 8 - ((info >>> 15) & 7);
        if (x < 0 || x > W - 8) continue;
        (row ||= []).push(x, h >>> 0);
        at.set(y * 512 + x, h >>> 0);
      }
      if (row) rows.push({ y, cells: row });
    }
  }

  charAt(x, y) { const h = this.at.get(y * 512 + x); return h === undefined ? undefined : this.tbl.get(h); }

  // what a cell shows: 0 nothing, 1 empty (blank, a mark, or a tile marked "not text"), 2 a known letter, 3 a tile nobody taught
  /**
   * A window's side: the same tile right above and right below (text never stacks the same
   * letter in rows 8 pixels apart). Never a letter, whatever it was named (Bodycon Quest's
   * border was learned as よ).
   */
  border(x, y, h) {
    return h !== undefined && !BLANK.has(h) && this.at.get((y - 8) * 512 + x) === h && this.at.get((y + 8) * 512 + x) === h;
  }

  kind(k) {
    const h = this.at.get(k);
    if (h === undefined) return 0;
    { const x = k % 512; if (this.border(x, (k - x) / 512, h)) return 3; }
    const c = this.tbl.get(h);
    if (c === undefined) {
      if (BLANK.has(h)) return 1;
      // a tile drawn all in the background's color shows nothing: empty space (the gap in SIDE.B にして下さい)
      let e = this.empty.get(k);
      if (e === undefined) { const x = k % 512; this.empty.set(k, e = this.look(x, (k - x) / 512).t === 0); }
      return e ? 1 : 3;
    }
    return c === " " || c === "" || MARKS[c] ? 1 : 2;
  }

  /**
   * The text, one block per window. A window is found from its empty inside:
   * the blank cells around the letters, up to the window's border. Its lines
   * are read top to bottom, so the whole window is translated at once and the
   * English can cover all of it.
   */
  read() {
    const { at } = this, comp = new Map(), wins = [];
    this.empty = new Map();                  // cells that show nothing, this frame
    const N = [-8, 8, -8 * 512, 8 * 512];
    for (const k of at.keys()) {
      if (this.kind(k) !== 2) continue;
      for (const d of N) {
        const s = k + d;
        if (comp.has(s) || this.kind(s) !== 1) continue;
        const w = { x0: 1e9, y0: 1e9, x1: -1, y1: -1, letters: new Set() };
        wins.push(w);
        comp.set(s, w);
        const stack = [s];
        while (stack.length) {
          const q = stack.pop(), x = q % 512, y = (q - x) / 512;
          if (x < w.x0) w.x0 = x; if (x > w.x1) w.x1 = x; if (y < w.y0) w.y0 = y; if (y > w.y1) w.y1 = y;
          for (const e of N) { const n = q + e; if (!comp.has(n) && this.kind(n) === 1) { comp.set(n, w); stack.push(n); } }
        }
      }
      for (const d of N) { const w = comp.get(k + d); if (w) { w.letters.add(k); break; } }
    }
    const blocks = [];
    for (const w of wins) {
      if (w.letters.size < MIN_CHARS) continue;
      if (w.x1 - w.x0 >= 232 && w.y1 - w.y0 >= 200) {     // no border: the empty space is the whole screen
        let x0 = 1e9, y0 = 1e9, x1 = -1, y1 = -1;
        for (const k of w.letters) { const x = k % 512, y = (k - x) / 512; x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
        Object.assign(w, { x0: Math.max(0, x0 - 8), y0: Math.max(0, y0 - 8), x1: Math.min(W - 8, x1 + 8), y1: Math.min(H - 8, y1 + 8) });
      }
      let lines = [];
      let unknown = 0, divided = false, cursor = false, picker = false;
      for (let y = w.y0; y <= w.y1; y += 8) {
        let line = "", n = 0, odd = 0, lx = -1;
        const seq = [], cells = [];
        for (let x = w.x0; x <= w.x1; x += 8) {
          const k = y * 512 + x, kind = this.kind(k);
          if (kind === 2 || kind === 3) { seq.push(hex(at.get(k))); cells.push({ x, h: at.get(k), c: kind === 2 ? this.tbl.get(at.get(k)) : undefined }); }
          if (kind === 2) {
            let c = this.tbl.get(at.get(k));
            const above = this.charAt(x, y - 8);              // a mark on the row above
            if (above && MARKS[above]) c = (c + MARKS[above]).normalize("NFC");
            line += c;
            n++;
            if (lx < 0) lx = x;
          } else if (kind === 3) { line += "\ufffd"; odd++; }
          else if (kind === 1 && MARKS[this.charAt(x, y)] && line && line.at(-1) !== " ") {
            line = line.slice(0, -1) + (line.at(-1) + MARKS[this.charAt(x, y)]).normalize("NFC");   // a mark written after its letter
          } else line += " ";
        }
        if (odd && this.ocrText.size) {                      // read by the OCR as a whole, a tile of it still unnamed
          const o = this.ocrText.get(seq.join(","));
          if (o) { line = o; n += odd; odd = 0; if (lx < 0) lx = w.x0; }
        }
        if (odd) {      // a cursor, ornament or picture beside the words (▶ あか, ・・・ なまえ ・・・, an icon): not part of the text
          // (several groups, a picture's frame and its edge, in a window with no border: Maerchen Veil's text column)
          for (let was = ""; was !== line;) { was = line; line = line.replace(/^ *\ufffd{1,8} +(?=\S)/, "").replace(/(?<=\S) +\ufffd{1,8} *$/, ""); }
          odd = (line.match(/\ufffd/g) || []).length;
        }
        if (!n) continue;                                     // a row of marks, or a picture
        if (pickerRow(line)) { picker = true; this.namePicker(cells); continue; }   // name entry: the letters to pick from stay visible, untranslated
        if (odd >= n) continue;                               // mostly tiles nobody can read (a status line in another font): left as it is
        if (!/[\u3041-\u30ff]/.test(line)) continue;          // no Japanese in it (numbers, a status line): nothing to translate
        // one dot tile for 。、・ in some games: a ・ only joins katakana words (ロード・セーブ)
        const text = line.replace(/ +/g, " ").trim().replace(/・(?![ァ-ヺ])|(?<![ァ-ヺー])・/g, "、")
          .replace(/(?<=[ぁ-ヺ])一/g, "ー");                  // the long-vowel bar named as the kanji 一 (ふれいや一)
        if (DECO.test(text)) { divided = true; continue; }      // a divider (ーーーー) stays as the game drew it
        if (lx >= 8 && this.charAt(lx - 8, y) === "") cursor = true;   // a cursor (taught as "not text") points at it
        unknown += odd;
        lines.push({ x: lx, y, text });
      }
      if (picker) lines = lines.filter((l) => !spacedLetters(l.text));
      if (!lines.length) continue;
      const spaced = lines.some((l) => l.text.includes(" "));      // games that space their words
      // a menu: short lines, no sentences. Each option is translated on its own and stays on its row
      const short = lines.every((l) => [...l.text].length <= 12 && !/[。、「」]/.test(l.text));
      const menu = picker || (short && (cursor || divided || lines.length >= 2));   // beside a letter picker: each line in place
      blocks.push({ ...w, lines, menu, text: menu ? lines.map((l) => l.text).join("\n") : lines.map((l) => l.text).join(spaced ? " " : ""), unknown, key: `${w.x0},${w.y0}` });
    }
    // text drawn with sprites, while it's still there: one block for lines one under the other
    const sl = [];
    for (const t of this.spriteText.values()) if (this.spriteHash(t) === t.hash) sl.push(t);
    sl.sort((a, b) => a.y0 - b.y0 || a.x0 - b.x0);
    const groups = [];
    for (const t of sl) {
      const g = groups.find((g) => t.y0 - g.at(-1).y1 <= 8 && t.x0 < g.at(-1).x1 + 8 && t.x1 > g.at(-1).x0 - 8);
      if (g) g.push(t); else groups.push([t]);
    }
    for (const g of groups) {
      let x0 = Math.min(...g.map((t) => t.x0)), x1 = Math.max(...g.map((t) => t.x1));
      const y0 = Math.max(0, g[0].y0 - 2), y1 = Math.min(H, g.at(-1).y1 + 2);
      // room for the English: spread over the plain background beside it (up to 48 pixels each side)
      const bgc = this.vBg[y0 * W + Math.max(0, x0 - 1)] & 0x3f;
      const plain = (x) => { for (let y = y0; y < y1; y++) if ((this.vBg[y * W + x] & 0x3f) !== bgc || !(this.vSp[y * W + x] & 0x80)) return false; return true; };
      for (let i = 0; i < 48 && x0 > 0 && plain(x0 - 1); i++) x0--;
      for (let i = 0; i < 48 && x1 < W && plain(x1); i++) x1++;
      const text = g.map((t) => t.text).join("");
      blocks.push({ x0, y0, x1: x1 - 8, y1: y1 - 8, lines: g.map((t) => ({ x: t.x0, y: t.y0, text: t.text })), menu: false,
        text, unknown: 0, key: `s${g[0].x0},${g[0].y0}`, letters: new Set(), sprite: { bg: bgc, fg: g[0].fg } });
    }
    this.unknown = blocks.reduce((n, b) => n + b.unknown, 0);
    return blocks;
  }

  /**
   * A letter picker is the game's font in kana-table order: a letter nobody named yet, in a
   * group like ラリルレ? or な????, is the one its place stands for. A group counts only when at
   * least two of its known letters agree on where in the table it starts.
   */
  namePicker(cells) {
    const groups = [];
    for (const c of cells) {
      const g = groups.at(-1);
      if (g && c.x === g.at(-1).x + 8) g.push(c); else groups.push([c]);
    }
    for (const g of groups) {
      if (g.length < 3 || !g.some((c) => c.c === undefined)) continue;
      const fits = [];
      for (const o of ORDERS) for (let s = 0; s + g.length <= o.length; s++) {
        let agree = 0, wrong = 0;
        g.forEach((c, i) => { if (c.c === undefined) return; if (c.c === o[s + i]) agree++; else wrong++; });
        if (agree >= 2 && wrong <= 1 && agree > wrong) fits.push([o, s]);   // one letter may have been named wrong (タ read as 号)
      }
      if (fits.length !== 1) continue;                     // no place, or more than one: guess nothing
      const [o, s] = fits[0];
      g.forEach((c, i) => {
        if (c.c !== undefined || this.tbl.has(c.h)) return;
        this.tbl.set(c.h, o[s + i]);
        this.pickerFound[hex(c.h)] = o[s + i];
        this.lastFrame = -1;                               // read the screen again with it
      });
    }
  }

  /** Letters named from a picker since last asked (they join the game's table on the server). */
  takePicker() {
    const f = this.pickerFound;
    this.pickerFound = {};
    return Object.keys(f).length ? f : null;
  }

  // ------------------------------------------------------------ translating
  follow() {
    const seen = new Set();
    for (const b of this.blocks) {
      seen.add(b.key);
      let s = this.boxes.get(b.key);
      if (!s) this.boxes.set(b.key, s = { text: "", still: 0, shown: null });
      if (s.text !== b.text) { if (!b.menu && scrolled(s.text, b.text)) s.scrolls = true; s.text = b.text; s.still = 0; }
      else s.still++;
      if (s.scrolls && !b.menu) { this.followScroll(b, s); continue; }
      // a box that stays on screen untranslated (letters nobody taught, an answer that never came): reported once
      if (s.still === SETTLE * 8 && !s.shown && this.report && !(this.reported ||= new Set()).has(b.text)) {
        this.reported.add(b.text);
        this.report(b.unknown ? "untaught" : "untranslated", null, { block: { text: b.text, lines: b.lines, unknown: b.unknown, menu: b.menu, box: [b.x0, b.y0, b.x1, b.y1] },
          asked: [...this.done.entries()].slice(-8).map(([k, v]) => ({ ja: k, en: typeof v === "string" ? v : v === null ? "(waiting)" : v?.error || null })) });
      }
      const parts = b.menu ? b.lines.map((l) => l.text) : [b.text];
      if (s.still === SETTLE && !b.unknown) for (const t of parts) this.ask(t, b.menu && parts);   // never half a text: it would translate into nonsense
      const en = parts.map((t) => this.done.get(t));
      if (en.every((e) => typeof e === "string")) s.shown = { src: b.text, en: b.menu ? en : en[0] };
      else if (s.shown && !b.text.startsWith(s.shown.src)) s.shown = null;   // a new page, not more of the same
      b.shown = s.shown;
    }
    for (const k of this.boxes.keys()) if (!seen.has(k)) this.boxes.delete(k);
  }

  /**
   * Text that scrolls up a column a line at a time (Maerchen Veil's story): each sentence is
   * translated once, when it's whole, and the English follows the column: the sentences on
   * screen, the newest at the bottom. A sentence whose start has scrolled away is the one it
   * was when whole.
   */
  followScroll(b, s) {
    const all = sentences(b.text), keys = [];
    const asked = (s.asked ||= []);
    all.whole.forEach((t, i) => {
      const k = asked.find((a) => a === t || (a.endsWith(t) && t.length >= 2)) || t;
      if (keys.at(-1) === k) return;                           // a line drawn twice mid-scroll
      keys.push(k);
      // the newest sentence may still be typing (「ここは・・? before its 」): it waits like any box
      const ready = i < all.whole.length - 1 || all.rest ? SETTLE / 3 : SETTLE;
      if (k === t && !asked.includes(t) && s.still >= ready) { asked.push(t); if (asked.length > 60) asked.shift(); this.ask(t, false); }
    });
    // the last words, when they stay put a while with no full stop (a sign, a name)
    if (all.rest && s.still >= SETTLE * 2 && !keys.length) { keys.push(all.rest); this.ask(all.rest, false); }
    const en = keys.map((k) => this.done.get(k)).filter((e) => typeof e === "string");
    if (en.length) s.shown = { src: b.text, en: en.join(" "), tail: true };
    b.shown = s.shown;
  }

  /** What the reader has now, for a player's report: its boxes and what was asked. */
  snapshot() {
    // the English as drawn in the core's layer (NES colors + 1), for a player's report: dark and
    // light as the NES palette's rows go (exact colors don't matter: where it sits does)
    let over = null;
    if (this.layer && !this.subtitles) {
      const L = new Uint8Array(this.M.HEAPU8.buffer, this.lptr, W * H);
      if (L.some((v) => v)) {
        over = document.createElement("canvas");
        over.width = W; over.height = H;
        const g = over.getContext("2d"), img = g.createImageData(W, H), px = new Uint32Array(img.data.buffer);
        for (let i = 0; i < L.length; i++) {
          if (!L[i]) continue;
          const c = L[i] - 1, lo = c & 15, v = lo >= 13 ? 0 : [96, 160, 224, 255][c >> 4];
          px[i] = (255 << 24 | v << 16 | v << 8 | v) >>> 0;
        }
        g.putImageData(img, 0, 0);
      }
    }
    return { png: null, over, detail: { style: this.subtitles ? "subtitles" : "replace", blocks: this.blocks.map((b) => ({ text: b.text, unknown: b.unknown, menu: b.menu, en: b.shown?.en ?? null, box: [b.x0, b.y0, b.x1, b.y1] })),
      asked: [...this.done.entries()].slice(-12).map(([k, v]) => ({ ja: k, en: typeof v === "string" ? v : v === null ? "(waiting)" : v?.error || null })), known: this.tbl.size } };
  }

  ask(text, menu) {          // menu: all the options of its menu (they tell what kind of command each is)
    if (this.done.has(text) || !this.translate) return;
    this.done.set(text, null);
    this.translate(text, menu).then((en) => {
      this.done.set(text, en || "");
      this.onChange();
    }, (e) => {
      this.done.set(text, { error: String(e?.message || e) });
      this.onChange(e);
    });
  }

  // ------------------------------------------------------------ drawing
  rgb(y, c) {
    const raw = this.M._rcade3d_raw(), l = this.vLine;
    const v = this.vPal[(raw ? 256 + (l[y * 4 + 1] << 6) : l[y * 4]) + (c & 0x3f)];
    return 0xff000000 | (v & 0xff) << 16 | (v & 0xff00) | ((v >>> 16) & 0xff);   // RGBA in memory order
  }

  colors(b) {
    const { vBg } = this;
    if (b.sprite) return this.layer ? { bg: b.sprite.bg + 1, fg: b.sprite.fg + 1 } : { bg: this.rgb(b.y0, b.sprite.bg), fg: this.rgb(b.y0, b.sprite.fg) };
    // the window's own color: under an empty cell; the letters: their commonest other color
    let bgc = -1;
    for (let y = b.y0; y <= b.y1 && bgc < 0; y += 8) for (let x = b.x0; x <= b.x1; x += 8) if (this.charAt(x, y) === " ") { bgc = vBg[y * W + x] & 0x3f; break; }
    const n = new Map();
    for (const k of b.letters) {
      const x = k % 512, y = (k - x) / 512;
      for (let r = 0; r < 8; r++) for (let q = 0; q < 8; q++) { const c = vBg[(y + r) * W + x + q] & 0x3f; n.set(c, (n.get(c) || 0) + 1); }
    }
    if (bgc < 0) bgc = [...n.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? 0x0f;
    n.delete(bgc);
    const fg = [...n.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? 0x30;
    return this.layer ? { bg: bgc + 1, fg: fg + 1 } : { bg: this.rgb(b.y0, bgc), fg: this.rgb(b.y0, fg) };
  }

  draw() {
    // into the core's layer (NES color + 1, whole 256 x 240 picture), or the canvas (RGBA, cropped)
    const L = this.layer && new Uint8Array(this.M.HEAPU8.buffer, this.lptr, W * H);
    const [cx0, cy0] = L ? [0, 0] : this.crop, w = L ? W : this.canvas.width, h = L ? H : this.canvas.height, px = L || this.px;
    px.fill(0);
    let caption = "", paging = false;
    if (this.subtitles) {                                // the Japanese stays; the English, top to bottom, under it
      caption = this.blocks.filter((b) => b.shown).sort((a, b) => a.y0 - b.y0)
        .map((b) => (Array.isArray(b.shown.en) ? b.shown.en.join(" / ") : b.shown.en)).join("\n");
      if (!L) this.ctx.putImageData(this.img, 0, 0);
      if (caption !== this.caption) { this.caption = caption; this.onChange(); }
      if (this.pager) { clearInterval(this.pager); this.pager = null; }
      return;
    }
    for (const b of this.blocks) {
      if (!b.shown) continue;
      const { bg, fg } = this.colors(b);
      // what must stay visible inside the window: sprites (a character, a cursor) and tiles that
      // aren't text (a picture, an icon). The English goes around them.
      const keep = b.sprite ? null : this.keepMask(b);     // sprite text: its sprites are what the English covers
      // the layout: around what stays visible only for something big (a character, a picture);
      // a blinking arrow or cursor shows through the cover. Once around, it stays so while the
      // text is the same, or the English would jump each time the arrow blinks
      const st = this.boxes.get(b.key);
      if (st && st.aroundFor !== b.shown.src) { st.aroundFor = b.shown.src; st.around = false; }
      if (st && keep && this.keepCount > 128) st.around = true;
      const around = keep && (st ? st.around : this.keepCount > 128);
      const fill = (x0, y0, x1, y1) => {                 // NES pixels, x1/y1 excluded
        for (let y = Math.max(0, y0); y < Math.min(H, y1); y++) for (let x = Math.max(0, x0); x < Math.min(W, x1); x++) {
          if (keep && keep[y * W + x]) continue;
          const X = x - cx0, Y = y - cy0;
          if (X >= 0 && X < w && Y >= 0 && Y < h) px[Y * w + X] = bg;
        }
      };
      if (b.menu) {                                      // each option on its own row; the cursor beside it stays
        b.lines.forEach((l, i) => {
          const x0 = l.x - cx0, x1 = b.x1 + 8 - cx0, y0 = l.y - 8 - cy0, y1 = l.y + 8 - cy0;
          fill(x0 + cx0, y0 + cy0, x1 + cx0, y1 + cy0);
          // one line; or two, using the empty row above the option (where its voicing marks go)
          const t = wrap(b.shown.en[i], x1 - x0), rows = i && b.lines[i - 1].y >= l.y - 8 ? 1 : 2;
          if (t.length > rows) { caption = b.shown.en.join(" / "); t.length = rows; t[rows - 1] = t[rows - 1].replace(/\s*\S*$/, "") + "..."; }
          t.forEach((line, j) => drawLine(px, w, h, line, x0, l.y + 1 - (t.length - 1 - j) * 8 - cy0, fg));
        });
        continue;
      }
      if (around) { caption = this.drawAround(b, keep, fill, px, w, h, cx0, cy0, fg) || caption; continue; }
      // a window of only text: cover all of its inside, so none of the Japanese shows through
      const ax0 = b.x0 - cx0, ay0 = b.y0 - cy0, ax1 = b.x1 + 8 - cx0, ay1 = b.y1 + 8 - cy0;
      fill(b.x0, b.y0, b.x1 + 8, b.y1 + 8);
      const pad = ax1 - ax0 >= 48 ? 3 : 1, width = ax1 - ax0 - pad * 2;
      let lines = wrap(b.shown.en, width), step = LINE;
      const room = () => Math.floor((ay1 - ay0 - pad * 2 + 1) / step);
      if (lines.length > room()) step = 8;
      if (lines.length > room() && b.shown.tail) {       // scrolling text: its newest lines, like the game's
        lines = lines.slice(-Math.max(1, room()));
      } else if (lines.length > room()) {                // still too long: a page at a time, in the window
        const n = Math.max(1, room()), pages = Math.ceil(lines.length / n);
        const pg = (this.pages ||= new Map()), at = pg.get(b.key);
        const t0 = at && at.en === b.shown.en ? at.t : performance.now();
        if (!at || at.en !== b.shown.en) { pg.set(b.key, { en: b.shown.en, t: t0 }); if (pg.size > 40) pg.delete(pg.keys().next().value); }
        const page = Math.floor((performance.now() - t0) / PAGE_MS) % pages;
        lines = lines.slice(page * n, page * n + n);
        paging = true;
      }
      // scrolling text: the English at the bottom of the column, where the game writes its new lines
      const top = b.shown.tail ? Math.max(ay0 + pad, ay1 - pad - lines.length * step) : ay0 + pad;
      lines.forEach((t, i) => drawLine(px, w, h, t, ax0 + pad, top + i * step, fg));
    }
    if (!L) this.ctx.putImageData(this.img, 0, 0);
    if (caption !== this.caption) { this.caption = caption; this.onChange(); }
    // turn the pages while there are some
    if (paging && !this.pager) this.pager = setInterval(() => { if (!this.dead) this.draw(); }, 500);
    else if (!paging && this.pager) { clearInterval(this.pager); this.pager = null; }
  }

  /** NES pixels inside the window that must stay visible (1), or null when it holds only text. */
  keepMask(b) {
    const m = this.keep ||= new Uint8Array(W * H);
    let any = false, n = 0;
    const x1 = Math.min(W, b.x1 + 8), y1 = Math.min(H, b.y1 + 8);
    m.fill(0, b.y0 * W, y1 * W);
    for (let y = b.y0; y < y1; y++) for (let x = b.x0; x < x1; x++)
      if (!(this.vSp[y * W + x] & 0x80)) { m[y * W + x] = 1; any = true; n++; }
    for (let y = b.y0; y <= b.y1; y += 8) for (let x = b.x0; x <= b.x1; x += 8) {
      const k = y * 512 + x, kind = this.kind(k);
      if (kind !== 3 && !(kind === 1 && this.tbl.get(this.at.get(k)) === "")) continue;    // a picture, an icon, a cursor tile
      for (let r = y; r < Math.min(H, y + 8); r++) m.fill(1, r * W + x, r * W + Math.min(W, x + 8));
      any = true;
      n += 64;
    }
    this.keepCount = n;
    return any ? m : null;
  }

  /**
   * A window that also holds a picture: the English goes only where the Japanese was, line by
   * line (and the empty row above a line, where its voicing marks sit), reaching right as far as
   * nothing needs to stay visible. What doesn't fit goes in the caption.
   */
  drawAround(b, keep, fill, px, w, h, cx0, cy0, fg) {
    const clear = (x, y0, y1) => { for (let y = y0; y < y1; y++) if (keep[y * W + x]) return false; return true; };
    const slots = [];
    b.lines.forEach((l, i) => {
      // how far the Japanese reaches, and how far the row is free
      let end = l.x;
      for (let x = l.x; x <= b.x1; x += 8) if (this.kind(l.y * 512 + x) === 2) end = x + 8;
      const above = l.y - 8 >= b.y0 && (i === 0 || b.lines[i - 1].y < l.y - 8);
      const y0 = above ? l.y - 8 : l.y, y1 = l.y + 8;
      let x1 = end;
      while (x1 < b.x1 + 8 && clear(x1, y0, y1)) x1++;
      fill(l.x, y0, end, y1);                            // the Japanese itself is always covered
      fill(end, y0, x1, y1);
      if (above) slots.push({ x: l.x, y: l.y - 7, w: x1 - l.x - 1, above: true });
      slots.push({ x: l.x, y: l.y + 1, w: x1 - l.x - 1 });
    });
    // the text's own rows when the English fits there, the empty rows above them too when it doesn't
    const own = slots.filter((s) => !s.above);
    let use = own, r = flow(b.shown.en, own.map((s) => s.w));
    if (!r.fits && own.length < slots.length) { use = slots; r = flow(b.shown.en, slots.map((s) => s.w)); }
    let { lines, fits } = r;
    if (b.shown.tail) {
      // scrolling text: the English in the bottom rows, where the game writes; the newest of it when it's long
      if (!fits) {
        const all = flow(b.shown.en, Array(64).fill(Math.min(...use.map((s) => s.w)))).lines;
        lines = all.slice(-use.length);
      }
      const off = use.length - lines.length;
      lines.forEach((t, i) => drawLine(px, w, h, t, use[off + i].x - cx0, use[off + i].y - cy0, fg));
      return "";
    }
    if (!fits && lines.length) lines[lines.length - 1] = lines.at(-1).replace(/\s*\S*$/, "") + "...";
    lines.forEach((t, i) => drawLine(px, w, h, t, use[i].x - cx0, use[i].y - cy0, fg));
    return fits ? "" : b.shown.en;
  }

  // ------------------------------------------------------------ teaching the letters
  /** The distinct tiles inside a rectangle of the picture (NES pixels), each as a picture and what it's known as. */
  tilesIn(x0, y0, x1, y1) {
    const out = new Map();
    for (const { y, cells } of this.rows) {
      if (y < y0 - 7 || y > y1) continue;
      for (let i = 0; i < cells.length; i += 2) {
        const x = cells[i], h = cells[i + 1];
        if (x < x0 - 7 || x > x1) continue;
        const k = hex(h);
        const t = out.get(k);
        if (t) { t.count++; continue; }
        out.set(k, { key: k, x, y, count: 1, char: this.tbl.get(h), image: this.tileImage(x, y) });
      }
    }
    return [...out.values()].sort((a, b) => a.y - b.y || a.x - b.x);
  }

  /**
   * The game's whole font, found in the emulator's memory: the tiles on screen
   * are looked for there, and where most of them sit together is the game's
   * graphics. Its tiles that look like letters (one color, a few pixels) are
   * listed in their order in memory, which in a font is the order of the
   * alphabet: あいうえお…
   */
  /**
   * Name the letters nobody taught, from the game's own font (see fontlearn.js). Only does the
   * work when tiles it hasn't looked at are on screen. Returns { key: character } it found
   * (already in use by the reader), or null.
   */
  async learn() {
    if (!this.rows?.length) return null;
    // a letter still unknown is looked for again after a while: the font it belongs to may only
    // have come into memory since (a status line's digits, seen in town, used in a sentence later)
    const tried = this.tried ||= new Map(), now = performance.now();
    let fresh = false;
    for (const { cells } of this.rows) for (let i = 1; i < cells.length; i += 2) {
      const h = cells[i];
      // (once, then again every RELEARN_MS while it stays unknown: Double Moon Densetsu's shop list,
      // its ド and 0 never named, because each tile was only ever looked for the first time it showed)
      if (!this.tbl.has(h) && !(now - (tried.get(h) ?? -Infinity) < RELEARN_MS)) { fresh = true; tried.set(h, now); }
    }
    this.learnTried = fresh;              // whether it looked at all (the player waits longer after a miss)
    if (!fresh) return null;
    const sheet = await this.fontSheetSoon();
    if (!sheet.length || this.dead) return null;
    await prepare(sheet);
    let found = learnFont(sheet);
    const kana = (f) => Object.values(f).filter((c) => /[\u3041-\u30f6]/.test(c)).length;
    if (kana(found) < 30) {                // its graphics memory isn't in kana order: look for the whole font
      const g = this.sourceScan(sheet);
      let r;
      while (!(r = g.next()).done) await new Promise((ok) => setTimeout(ok, 0));
      if (this.dead) return null;
      const latin = (f) => Object.values(f).filter((c) => /^[0-9A-Z]$/.test(c)).length;
      let bestSheet = null, bestLatin = null, latinFound = {};
      for (const cand of r.value) {           // each place that might be a font: the one whose kana line up, and the one whose digits and A-Z do
        await prepare(cand);
        if (this.dead) return null;
        const more = learnFont(cand);
        if (kana(more) > kana(found)) {        // kana the jumbled graphics memory seemed to name were chance; its digits and A-Z stay
          found = { ...Object.fromEntries(Object.entries(found).filter(([, c]) => !/[\u3041-\u30f6]/.test(c))), ...more };
          bestSheet = cand;
        }
        if (latin(more) > latin(latinFound) && latin(more) >= 6) { latinFound = Object.fromEntries(Object.entries(more).filter(([, c]) => /^[0-9A-Z]$/.test(c))); bestLatin = cand; }
      }
      for (const [k, c] of Object.entries(latinFound)) if (!(k in found)) found[k] = c;
      for (const sh of [bestSheet, bestLatin]) if (sh) for (const t of sh) if (!sheet.some((s) => s.key === t.key)) sheet.push(t);   // their shapes, for the marks below
    }
    // a few kana lined up by chance aren't a font: keep only what a real one gave (digits may stay)
    if (kana(found) < 15) for (const k of Object.keys(found)) if (/[\u3041-\u30f6]/.test(found[k])) delete found[k];
    const name = (h) => this.tbl.get(h) ?? found[hex(h)];
    // voicing marks, from where they sit on screen
    const bits = new Map(sheet.map((t) => [t.key, t.bits]));
    const cells = [];
    for (const [k, h] of this.at) {
      const key = hex(h);
      if (name(h) !== undefined || !bits.has(key)) continue;
      const y = Math.floor(k / 512), x = k % 512, below = this.at.get((y + 8) * 512 + x);
      if (below === undefined) continue;
      const b = bits.get(key);
      cells.push({ key, below: name(below), rows: Array.from({ length: 8 }, (_, r) => parseInt(b.slice(r * 2, r * 2 + 2), 16)) });
    }
    Object.assign(found, learnMarks(cells));
    // small dots (。、・), from where they sit after a letter
    const dots = [];
    for (const [k, h] of this.at) {
      const key = hex(h);
      if (name(h) !== undefined || found[key] !== undefined || !bits.has(key)) continue;
      const y = Math.floor(k / 512), x = k % 512, l = this.at.get(y * 512 + x - 8), r = this.at.get(y * 512 + x + 8);
      const b = bits.get(key);
      dots.push({ key, left: l === undefined ? undefined : name(l) ?? found[hex(l)], right: r === undefined ? undefined : BLANK.has(r) ? " " : name(r) ?? found[hex(r)],
        rows: Array.from({ length: 8 }, (_, i) => parseInt(b.slice(i * 2, i * 2 + 2), 16)) });
    }
    Object.assign(found, learnDots(dots));
    if (!Object.keys(found).length) return null;
    for (const [k, v] of Object.entries(found)) this.tbl.set(parseInt(k, 16) >>> 0, v);
    this.lastFrame = -1;                    // read the screen again with them
    return found;
  }

  /** The game's font (see fontScan): all at once, for Teach. */
  fontSheet() {
    const g = this.fontScan();
    let r;
    while (!(r = g.next()).done);
    return r.value;
  }

  /** The same, a slice of memory at a time between frames, so the game never stutters for it. */
  async fontSheetSoon() {
    const g = this.fontScan();
    let r;
    while (!(r = g.next()).done) await new Promise((ok) => setTimeout(ok, 0));
    return r.value;
  }

  *fontScan() {
    const want = new Set();
    for (const { cells } of this.rows) for (let i = 1; i < cells.length; i += 2) want.add(cells[i]);
    const plain = new Uint32Array(4);
    want.delete(tileHash(plain, 0)); plain.fill(0xffffffff); want.delete(tileHash(plain, 0));
    // tiles can start on any 8 bytes (a game's graphics memory isn't always on 16)
    // only tiles that look like letters count: a picture on screen has more different tiles than a line of text
    const hits = [], hh = [], SLICE = 1 << 17;
    for (let base = 0; ; base += SLICE) {
      const H8 = this.M.HEAPU8, u32 = new Uint32Array(H8.buffer, 0, H8.length >> 2);
      if (base >= u32.length - 4) break;
      const end = Math.min(u32.length - 4, base + SLICE);
      for (let i = base; i < end; i += 2) { const h = tileHash(u32, i); if (want.has(h) && glyphOf(H8, i * 4)) { hits.push(i * 4); hh.push(h); } }
      yield;
    }
    if (!hits.length) return [];
    // the 8 KB holding the most DIFFERENT tiles of the screen: the graphics memory has each of
    // them once, while a buffer elsewhere can repeat one simple tile (a line) many times
    let best = [0, 0], most = 0;
    const n = new Map();
    for (let a = 0, b = 0; b < hits.length; b++) {
      n.set(hh[b], (n.get(hh[b]) || 0) + 1);
      while (hits[b] - hits[a] >= 8192) { const c = n.get(hh[a]) - 1; if (c) n.set(hh[a], c); else n.delete(hh[a]); a++; }
      if (n.size > most) { most = n.size; best = [a, b]; }
    }
    const H8 = this.M.HEAPU8, u32 = new Uint32Array(H8.buffer, 0, H8.length >> 2);
    const phase = hits[best[0]] % 16;
    const from = Math.max(phase, hits[best[0]] - 4096), to = Math.min(H8.length - 16, hits[best[1]] + 4096);
    const out = [];
    for (let o = from; o <= to && out.length < 768; o += 16) {
      const m = glyphOf(H8, o);
      if (!m) continue;                                   // empty, a solid block, or a picture
      const h = tileHash(u32, o >> 2);
      let bits = "";                                     // its shape, one bit per pixel (8 bytes as hex): to recognize it
      for (const r of m) bits += r.toString(16).padStart(2, "0");
      out.push({ key: hex(h), char: this.tbl.get(h), bits, get image() { return maskImage(m); }, o });   // its picture only when Teach shows it
    }
    out.from = from;
    out.to = to;
    return out;
  }

  /**
   * Some games keep only the letters a text needs in their graphics memory, in the order they
   * appear (Cleopatra no Mahou). Their whole font is elsewhere in memory (the disk, the program),
   * in kana order, often as plain 1-bit shapes. Find it from the shapes of the letters on screen,
   * and work out how the game turns a shape into the tile it draws, so each letter of it gets the
   * name its tile will have on screen.
   */
  *sourceScan(sheet) {
    const shapes = new Map();            // middle rows of a shape (bytes 2..5) -> sheet entries
    const raw = (o) => this.M.HEAPU8.slice(o, o + 16);
    for (const t of sheet) {
      const r = rowsOf(t.bits);
      if (r.reduce((n, v) => n + popcount(v), 0) < 5) continue;
      const k = (r[2] | r[3] << 8 | r[4] << 16 | r[5] << 24) >>> 0;
      if (!k) continue;
      if (!shapes.has(k)) shapes.set(k, []);
      shapes.get(k).push({ t, r, raw: raw(t.o) });
    }
    if (shapes.size < 4) return [];
    const hits = [], who = [], SLICE = 1 << 19;
    for (let base = 0; ; base += SLICE) {
      const H8 = this.M.HEAPU8, n = H8.length - 8;
      if (base >= n) break;
      const end = Math.min(n, base + SLICE);
      for (let o = base; o < end; o++) {
        const k = (H8[o + 2] | H8[o + 3] << 8 | H8[o + 4] << 16 | H8[o + 5] << 24) >>> 0;
        if (!k) continue;
        const c = shapes.get(k);
        if (!c) continue;                  // (the graphics memory itself too: a font can sit in it, in order, beside the jumbled letters)
        for (const e of c) if (H8[o] === e.r[0] && H8[o + 1] === e.r[1] && H8[o + 6] === e.r[6] && H8[o + 7] === e.r[7]) { hits.push(o); who.push(e); break; }
      }
      yield;
    }
    if (!hits.length) return [];
    this.lastSourceHits = hits.length;
    yield;
    // the places (4 KB each) holding the most different letters of the screen: a few of them, as a
    // copy of just the letters on screen can hold more of them than the whole font does
    // places where matches cluster (each less than 512 bytes from the next), ranked by how many
    // different letters of the screen they hold
    const groups = [];
    for (let i = 0; i < hits.length; i++) {
      const g = groups.at(-1);
      if (g && hits[i] - hits[g[2]] < 512) { g[2] = i; g[3].add(who[i]); }
      else groups.push([0, i, i, new Set([who[i]])]);
    }
    for (const g of groups) g[0] = g[3].size;
    const picked = groups.filter((g) => g[0] >= 4).sort((x, y) => y[0] - x[0]).slice(0, 8);
    const sheets = [];
    for (const [, a, b] of picked) { const sh = this.sourceSheet(hits, who, [a, b], sheet); if (sh.length) sheets.push(sh); yield; }
    return sheets;
  }

  sourceSheet(hits, who, best, sheet) {
    // where its letters start (most of the matches agree; a stray one elsewhere doesn't), and how far
    // apart they are (8 bytes: 1-bit shapes; 16: tiles)
    const phases = new Map();
    for (let i = best[0]; i <= best[1]; i++) phases.set(hits[i] % 8, (phases.get(hits[i] % 8) || 0) + 1);
    const phase = [...phases].sort((a, b) => b[1] - a[1])[0][0];
    const mine = [];
    for (let i = best[0]; i <= best[1]; i++) if (hits[i] % 8 === phase) mine.push(i);
    if (mine.length < 4) return [];
    let step = 0;
    for (const i of mine) step = gcd(step, hits[i] - hits[mine[0]]);
    step = step % 16 === 0 ? 16 : 8;
    // a tile with the shape in both its planes matches twice, 8 bytes apart: those are 16-byte tiles
    if (step === 8) {
      const at = new Map(mine.map((i) => [hits[i], who[i]]));
      const twice = mine.filter((i) => at.get(hits[i] + 8) === who[i]).length;
      if (twice * 2 >= mine.length * 0.8) {
        step = 16;
        const keep = mine.filter((i) => at.get(hits[i] + 8) === who[i]);
        mine.length = 0;
        mine.push(...keep);
      }
    }
    // how a shape becomes the tile on screen: each plane is the shape, its inverse, empty or full
    const ways = [(r) => r, (r) => ~r & 0xff, () => 0, () => 0xff];
    const votes = new Map();
    for (const i of mine) {
      const e = who[i];
      for (let p0 = 0; p0 < 4; p0++) for (let p1 = 0; p1 < 4; p1++) {
        let ok = true;
        for (let r = 0; r < 8 && ok; r++) ok = e.raw[r] === ways[p0](e.r[r]) && e.raw[r + 8] === ways[p1](e.r[r]);
        if (ok) votes.set(p0 * 4 + p1, (votes.get(p0 * 4 + p1) || 0) + 1);
      }
    }
    if (!votes.size) return [];
    const way = [...votes].sort((a, b) => b[1] - a[1])[0][0], f0 = ways[way >> 2], f1 = ways[way & 3];
    const H8 = this.M.HEAPU8, tile = new Uint8Array(16), t32 = new Uint32Array(tile.buffer);
    const first = hits[mine[0]], last = hits[mine.at(-1)];
    const from = Math.max(first % step, first - 1024 - ((1024) % step)), to = Math.min(H8.length - 8, last + 1024);
    const out = [];
    for (let o = from; o <= to && out.length < 640; o += step) {
      const r = Array.from(H8.subarray(o, o + 8));
      const ink = r.reduce((n, v) => n + popcount(v), 0);
      if (ink < 3 || ink > 44) continue;
      for (let i = 0; i < 8; i++) { tile[i] = f0(r[i]); tile[i + 8] = f1(r[i]); }
      const h = tileHash(t32, 0), key = hex(h);
      out.push({ key, char: this.tbl.get(h), bits: r.map((v) => v.toString(16).padStart(2, "0")).join(""), get image() { return maskImage(r); }, o });
    }
    return out;
  }

  // ------------------------------------------------------------ lines for OCR
  /** A cell as drawn: t 0 one color, 1 letter-like (two colors, few pixels), 2 a picture. */
  look(x, y) {
    const v = this.vBg;
    let a = -1, b = -1, na = 0, nb = 0;
    for (let r = 0; r < 8; r++) for (let q = 0; q < 8; q++) {
      const c = v[(y + r) * W + x + q] & 0x3f;
      if (a < 0 || c === a) { a = c; na++; } else if (b < 0 || c === b) { b = c; nb++; } else return this.lookEdge(x, y);
    }
    if (b < 0) return { t: 0, bg: a };
    const [bg, ink, n] = na >= nb ? [a, b, nb] : [b, a, na];
    return n <= 44 ? { t: 1, bg, fg: ink, n } : { t: 2 };
  }

  /**
   * A cell of three colors, one only along its top or bottom row: a letter with the edge of
   * its window through the cell (Fairytale draws its letters a pixel low, over the window's
   * bottom line). The edge isn't part of the letter.
   */
  lookEdge(x, y) {
    const v = this.vBg, n = new Map(), rows = new Map();
    for (let r = 0; r < 8; r++) for (let q = 0; q < 8; q++) {
      const c = v[(y + r) * W + x + q] & 0x3f;
      n.set(c, (n.get(c) || 0) + 1);
      if (n.size > 3) return { t: 2 };
      rows.set(c, (rows.get(c) || 0) | (1 << r));
    }
    const edge = [...rows].find(([, m]) => m === 1 || m === 0x80)?.[0];
    if (edge === undefined) return { t: 2 };
    const [p, q] = [...n.keys()].filter((c) => c !== edge);
    const [bg, ink] = n.get(p) >= n.get(q) ? [p, q] : [q, p];
    return n.get(ink) <= 44 ? { t: 1, bg, fg: ink, n: n.get(ink), edge } : { t: 2 };
  }

  /**
   * Lines of letter-like tiles where some tile has no name yet, finished (the same for two
   * looks in a row): each with its picture, for the server's OCR, and its tiles in order.
   */
  ocrLines() {
    // (each picture is read once: the same picture at another place on screen, a roof or a patch of
    // grass the town scrolls past, has the same reading. Double Moon Densetsu's town sent dozens of
    // them a second, used up the server's lines a minute, and its shop list was never read)
    const out = [], seen = new Set(), prev = this.ocrPrev || new Set(), batch = new Set();
    this.ocrPics ||= new Set();
    for (const { y, cells } of this.rows) {
      let run = null;
      const flush = () => {
        if (run && run.cells.length >= 2 && (run.unknown || run.unsure) && run.cells.some((c) => c.n > SMALL_INK)) {   // (not a row of marks alone)
          const x0 = run.cells[0].x, x1 = run.cells.at(-1).x + 8, top = run.marks ? y - 8 : y, h = y + 8 - top, w = x1 - x0;
          const ink = new Uint8Array(w * h);
          for (let yy = top; yy < y + 8; yy++) for (let x = x0; x < x1; x++) {
            const upper = yy < y;                             // the row above: only the mark tiles in it
            if (upper && !run.markAt.has(x - (x - x0) % 8)) continue;
            const c = this.vBg[yy * W + x] & 0x3f;
            if (c !== run.bg && !run.edges.has(c)) ink[(yy - top) * w + x - x0] = 1;
          }
          let hsh = 2166136261;
          for (let i = 0; i < ink.length; i++) hsh = Math.imul(hsh ^ ink[i], 16777619);
          const id = `${x0},${y},${w}x${h},${hsh >>> 0}`, pic = `${w}x${h},${hsh >>> 0}`;
          seen.add(id);
          if (prev.has(id) && !this.ocrAsked.has(id) && !this.ocrPics.has(pic) && !batch.has(pic)) batch.add(pic), out.push({ id, pic, w, h, ink, unknown: run.unknown, seq: run.cells.map((c) => c.key).join(","), cells: run.cells.map(({ key, known, above, n, auto }) => ({ key, known, above, n, auto })) });
        }
        run = null;
      };
      for (let i = 0; i < cells.length; i += 2) {
        const x = cells[i], h = cells[i + 1], l = this.look(x, y);
        if (l.t === 2 || (run && (l.bg !== run.bg || x - run.last > 24))) flush();
        if (l.t !== 1) continue;
        if (!run) run = { bg: l.bg, cells: [], unknown: 0, unsure: 0, marks: false, markAt: new Set(), last: x, edges: new Set() };
        if (l.edge !== undefined) run.edges.add(l.edge);
        if (l.bg !== run.bg) continue;
        run.last = x;
        let known = this.tbl.get(h);
        if (known === "" || known === " " || this.border(x, y, h)) { flush(); continue; }   // taught as "not text" (a cursor, a picture), or a window's side
        if (known === undefined && !BLANK.has(h)) run.unknown++;
        else if (known !== undefined && this.unsure?.has(h)) run.unsure++;
        // a mark tile above: a few pixels, in a tile that isn't a letter of the line above
        let above = null;
        if (y >= 8) {
          const ah = this.at.get((y - 8) * 512 + x), al = this.look(x, y - 8), ac = ah === undefined ? undefined : this.tbl.get(ah);
          if (ah !== undefined && al.t === 1 && al.bg === run.bg && al.n <= 10 && (ac === undefined || MARKS[ac])) {
            above = hex(ah); run.marks = true; run.markAt.add(x);
            if (ac === undefined) run.unknown++;
          }
        }
        if (MARKS[known]) continue;                       // a mark written after its letter is part of it
        run.cells.push({ x, key: hex(h), known, above, n: l.n, auto: !!this.unsure?.has(h) });
      }
      flush();
    }
    const sprites = [];
    for (const l of this.spriteLines()) {
      seen.add(l.id);
      const pic = l.id.slice(l.id.indexOf(",", l.id.indexOf(",") + 1) + 1);
      if (prev.has(l.id) && !this.ocrAsked.has(l.id) && !this.ocrPics.has(pic) && !batch.has(pic)) batch.add(pic), sprites.push({ ...l, pic });
    }
    this.ocrPrev = seen;
    // lines with letters nobody named first, then the checks; the longest of each first. Sprite text
    // goes before all of them (a picture made of tiles can offer dozens of short runs)
    out.sort((a, b) => ((b.unknown > 0) - (a.unknown > 0)) || b.cells.length - a.cells.length);
    return [...sprites, ...out];
  }

  /**
   * Text drawn with sprites (a short message, a sign): rows of sprite pixels up to 16 high,
   * in one or two colors, with gaps between groups of letters. Each for the OCR as a whole:
   * sprites have no tiles to name, so what the OCR reads is the line.
   */
  spriteLines() {
    const sp = this.vSp, out = [];
    const rowInk = (y, x0 = 0, x1 = W) => { let n = 0; for (let x = x0; x < x1; x++) if (!(sp[y * W + x] & 0x80)) n++; return n; };
    let y = 0;
    while (y < H) {
      if (!rowInk(y)) { y++; continue; }
      let y1 = y;
      while (y1 + 1 < H && rowInk(y1 + 1)) y1++;            // a line of letters ends at an empty row
      const h = y1 - y + 1;
      if (h >= 5 && h <= 16) {
        // groups of columns with ink, apart by more than 10 empty columns
        let x = 0;
        while (x < W) {
          let has = false;
          for (let r = y; r <= y1 && !has; r++) if (!(sp[r * W + x] & 0x80)) has = true;
          if (!has) { x++; continue; }
          let x1 = x, gap = 0;
          for (let q = x + 1; q < W && gap <= 10; q++) {
            let c = false;
            for (let r = y; r <= y1 && !c; r++) if (!(sp[r * W + q] & 0x80)) c = true;
            if (c) { x1 = q; gap = 0; } else gap++;
          }
          const w = x1 - x + 1;
          if (w >= 16) {
            const ink = new Uint8Array(w * h), colors = new Set();
            let n = 0, hsh = 2166136261;
            for (let r = 0; r < h; r++) for (let q = 0; q < w; q++) {
              const v = sp[(y + r) * W + x + q];
              if (v & 0x80) continue;
              ink[r * w + q] = 1; n++; colors.add(v & 0x3f);
            }
            for (let i = 0; i < ink.length; i++) hsh = Math.imul(hsh ^ ink[i], 16777619);
            const fill = n / (w * h);
            if (colors.size <= 2 && fill > 0.08 && fill < 0.6) {
              const rect = { x0: x, y0: y, x1: x1 + 1, y1: y1 + 1, hash: hsh >>> 0, fg: [...colors][0] };
              out.push({ id: `s${x},${y},${w}x${h},${rect.hash}`, w, h, ink, cells: [], sprite: rect });
            }
          }
          x = x1 + 1;
        }
      }
      y = y1 + 1;
    }
    return out;
  }

  /** The sprite pixels of a rectangle, as the hash spriteLines gives it: still the same text? */
  spriteHash({ x0, y0, x1, y1 }) {
    let hsh = 2166136261;
    for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) hsh = Math.imul(hsh ^ (this.vSp[y * W + x] & 0x80 ? 0 : 1), 16777619);
    return hsh >>> 0;
  }

  /** What a line read by OCR names: its tiles (see ocrname.js). */
  ocrName(line, readings) {
    this.ocrAsked.add(line.id);
    if (line.pic) this.ocrPics.add(line.pic);
    if (line.sprite) {                       // sprite text: the line is what the OCR read, if it's sure it's Japanese
      const best = readings.filter((r) => r.score >= 0.7).sort((a, b) => b.score - a.score)[0];
      if (best && (best.text.match(/[\u3041-\u30ff]/g) || []).length >= 2) {
        this.spriteText.set(line.sprite.hash, { ...line.sprite, text: cleanReading(best.text) });
        if (this.spriteText.size > 60) this.spriteText.delete(this.spriteText.keys().next().value);
        this.boxes?.clear();
      }
      return {};
    }
    const names = nameReadings(line.cells, readings, this.ocrVotes ||= new Map());
    // learned letters two readings lined up with and agreed on: checked, not asked about again
    for (const k of Object.keys(names)) if (k[0] === "=") {
      const h = parseInt(k.slice(1), 16) >>> 0;
      this.checked.add(h); this.unsure?.delete(h);
      delete names[k];
    }
    // a tile still without a name: until another line names it, this line reads as the OCR read it
    if (line.cells.some((c) => c.known === undefined && !(c.key in names))) {
      const best = readings.filter((r) => r.score >= 0.6).sort((a, b) => b.score - a.score)[0];
      if (best) { this.ocrText.set(line.seq, cleanReading(best.text)); this.boxes?.clear(); }
    }
    return names;
  }

  tileImage(x, y) {
    const c = document.createElement("canvas");
    c.width = c.height = 8;
    const ctx = c.getContext("2d"), img = ctx.createImageData(8, 8), p = new Uint32Array(img.data.buffer);
    for (let r = 0; r < 8; r++) for (let q = 0; q < 8; q++) p[r * 8 + q] = this.rgb(y + r, this.vBg[(y + r) * W + x + q]);
    ctx.putImageData(img, 0, 0);
    return c.toDataURL();
  }
}

function popcount(v) { v -= (v >> 1) & 0x55; v = (v & 0x33) + ((v >> 2) & 0x33); return (v + (v >> 4)) & 0x0f; }

/**
 * A tile that looks like a letter: exactly two colors (a letter on its background,
 * whichever colors the game uses), the letter being the rarer one with a few pixels.
 * Returns its 8 rows as bit masks (leftmost pixel = 0x80), or null.
 */
function glyphOf(H8, o) {
  const count = [0, 0, 0, 0], px = new Uint8Array(64);
  for (let r = 0; r < 8; r++) {
    const a = H8[o + r], b = H8[o + r + 8];
    for (let q = 0; q < 8; q++) { const v = ((a >> (7 - q)) & 1) | (((b >> (7 - q)) & 1) << 1); px[r * 8 + q] = v; count[v]++; }
  }
  const used = [0, 1, 2, 3].filter((v) => count[v]);
  if (used.length !== 2) return null;
  const ink = count[used[0]] <= count[used[1]] ? used[0] : used[1];
  if (count[ink] < 3 || count[ink] > 44) return null;
  const rows = [];
  for (let r = 0; r < 8; r++) { let m = 0; for (let q = 0; q < 8; q++) if (px[r * 8 + q] === ink) m |= 0x80 >> q; rows.push(m); }
  return rows;
}

function maskImage(rows) {
  const c = document.createElement("canvas");
  c.width = c.height = 8;
  const ctx = c.getContext("2d"), img = ctx.createImageData(8, 8), p = new Uint32Array(img.data.buffer);
  for (let r = 0; r < 8; r++) for (let q = 0; q < 8; q++) p[r * 8 + q] = rows[r] & (0x80 >> q) ? 0xffffffff : 0xff000000;
  ctx.putImageData(img, 0, 0);
  return c.toDataURL();
}

// tiles of one solid color (any of the four): empty space, without anyone teaching it
/** Did the text scroll up: the old text, less its first line or more, starts the new one? */
function scrolled(a, b) {
  const x = (a || "").replace(/ /g, ""), y = b.replace(/ /g, "");
  if (!x || x === y || y.startsWith(x)) return false;
  for (let k = 2; x.length - k >= 8; k++) if (y.startsWith(x.slice(k))) return true;
  return false;
}

/** The whole sentences of a text (up to 。！？ or a closing 」) and what's left after them. Spaces between Japanese words dropped. */
function sentences(text) {
  const t = text.replace(/(?<=[^\x00-\x7f]) +(?=[^\x00-\x7f])/g, "");
  const whole = [];
  let rest = t;
  for (const m of t.matchAll(/.*?(?:[。！？!?]+」?|」)/gu)) { const w = m[0].trim(); if (w) whole.push(w); rest = t.slice(m.index + m[0].length); }
  return { whole, rest: rest.trim() };
}

const BLANK = new Set([[0, 0], [255, 0], [0, 255], [255, 255]].map(([a, b]) => {
  const t = new Uint8Array(16);
  t.fill(a, 0, 8); t.fill(b, 8, 16);
  return tileHash(new Uint32Array(t.buffer), 0);
}));

function gcd(a, b) { while (b) [a, b] = [b, a % b]; return Math.abs(a); }
const rowsOf = (bits) => Array.from({ length: 8 }, (_, r) => parseInt(bits.slice(r * 2, r * 2 + 2), 16));

/**
 * One look at the text on the screen, with no reader running (it may be off): each line's
 * picture, for the server's OCR. Used to see whether a Disk System game is asking for another
 * side. Lines must hold still for two frames, so moving things aren't read.
 */
export async function screenLines(Module) {
  const release = useCapture(Module);
  try {
    const me = Object.create(NesText.prototype);
    Object.assign(me, { M: Module, ptr: Module._rcade3d_ptr(), palPtr: Module._rcade3d_palette(), tbl: new Map(), ocrAsked: new Set(), empty: new Map() });
    const frame = () => { me.views(); return me.vFrame[0]; };
    const next = async (f) => { for (let i = 0; i < 30 && frame() === f; i++) await new Promise((r) => setTimeout(r, 20)); };
    await next(frame());                      // the capture fills from the next frame
    let f = frame();
    me.grid(); me.ocrLines();
    await next(f);
    me.grid();
    return me.ocrLines();
  } finally {
    release();
  }
}

/**
 * The side a Disk System screen asks for, from the text on it as read: { disk (1-based, or 0
 * for this one), side (0 A, 1 B), or other: true for "turn it over" }, or null.
 * SIDE B / B SIDE / SIDE.B, Bめん / Bメン / B面, DISK 2のSIDE A, ディスク 2, うらがえして.
 */
export function diskPrompt(text) {
  const t = text.normalize("NFKC").toUpperCase().replace(/\s+/g, " ");
  const set = /セット|せっと|SET|INSERT|いれて|イレテ|入れ|して|シテ|にして|ニシテ/.test(t);
  const disk = +(t.match(/(?:DISK|ディスク|でぃすく)\s*(?:NO\.?\s*)?(\d)/) || [])[1] || 0;
  const m = t.match(/SIDE\W{0,2}([AB])(?![A-Z])/) || t.match(/(?<![A-Z])([AB])\W{0,2}SIDE/) || t.match(/(?<![A-Z])([AB])\s*(?:面|めん|メン|メ ン|め ん)/);
  // a line saying only "SIDE B" counts too (Touma Senki): the player ignores the side already in
  if (m && (set || /面|めん|メン/.test(t) || /^\W*SIDE\W{0,2}[AB]\W*$/.test(t))) return { disk, side: m[1] === "B" ? 1 : 0 };
  if (disk && set) return { disk, side: 0 };
  // "2のAメンをセット" with メン misread (Bodycon Quest: 2のA×ンをセット)
  const ds = set && t.match(/(\d)\s*の\s*([AB])(?![A-Z])/);
  if (ds) return { disk: +ds[1], side: ds[2] === "B" ? 1 : 0 };
  // "…めん を せっとして" with the letter misread (Fairytale's thin B reads as ロ): the other side
  if (/(?:面|めん|メン)\s*\S?\s*(?:を|ヲ|に|ニ)?\s*(?:せっと|セット|して|シテ)/.test(t)) return { other: true };
  if (/うらがえ|ウラガエ|裏返|ひっくりかえ|ヒックリカエ|TURN (?:THE )?DISK|FLIP/.test(t)) return { other: true };
  return null;
}
