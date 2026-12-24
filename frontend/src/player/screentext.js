/**
 * Live translation for any system: read the screen's text with the server's OCR and put the
 * English over it.
 *
 * The Famicom reader (nestext.js) knows each letter by its tile. Other systems draw text too
 * many ways for that, so this watches the picture instead:
 *
 * - Twice a second it shrinks the game's picture to 64 x 48 (about a millisecond: read inside
 *   an animation frame, right after the emulator drew, since the WebGL canvas keeps nothing).
 * - When the picture has held still about a second (a box of text finished printing), the core
 *   takes one screenshot at its own size, and the server finds and reads the lines on it
 *   (screenocr.py). Lines near each other are one box, translated together.
 * - The English is drawn over each box, in the box's own colors, at the screen's resolution;
 *   when the picture under a box changes, its English goes.
 *
 * Animation that never stops (water, a flame) is left out when judging whether the screen
 * holds still; and where text was found, its box is watched by itself: when its part of the
 * picture changes and settles again (the next text printed), it's read again at once. A screen that never holds still is read every few seconds anyway; only the
 * boxes whose part of the picture held still between the screenshot and the answer are shown.
 *
 * Text crawling up the screen (an intro's story, credits) never holds still: when the picture
 * keeps moving up, it's read every second instead, each line once (when it's wholly on
 * screen), and the English goes in the caption a sentence at a time.
 */

import { LINE, wrap, drawLine } from "./pixelfont.js";

const FW = 64, FH = 48;                  // the picture as it's watched
const STEP = 500;                        // ms between looks
const STILL = 2;                         // looks the same in a row: the screen holds still
const RESTLESS = 6;                      // looks: read a screen that never holds still anyway
const BUSY = 8, BUSY_MIN = 4;            // a cell that changed in 4 of the last 8 looks is animation
const CRAWL = 2;                         // looks in a row the picture moved up: text crawling up
const CRAWL_EVERY = 2;                   // looks between readings while it crawls
const CRAWL_GONE = 12;                   // looks after the crawl stopped that its caption stays
const PAGE_MS = 4000;                    // English too long for its box: a page this long, then the next
const CRAWL_TALL = 0.45;                 // a crawl moves this much of the screen's height at least (a dialogue box less)
const CRAWL_HOLD = 6;                    // looks crawl mode lasts after a reading saw the lines move up
const CONFIRM_MS = 200;                  // a box read once is read again this long after (not at the next look)
const QUICK_MS = 250;                    // text printing in a box: looked at again this soon, read as soon as it stops
// Catching up: text that's gone before its English comes (Bodycon Quest II) is read sooner, and
// its English shown late, long enough to read, the next waiting its turn. On by itself once two
// readings in a row lost their box to the game moving on; games whose text waits are unchanged.
const LOST_TO_CATCH_UP = 2;              // readings in a row
const HOLD_MS = [2000, 7000], HOLD_PER_CHAR = 45;   // how long late English stays: its length, within these
const QUEUE_MAX = 3;                     // English waiting its turn (beyond it, the oldest is dropped)
const HOLD_MAX_MS = 4000;                // the longest the game waits for one box's English
const HOLD_GRACE_MS = 180;               // English that comes sooner than this (the server knew it) never pauses the game
const ENDED = /[。．.！!？?」』）)…‥~〜ー♪]\s*$/;   // text that ends as a finished sentence does
const SENTENCE_END = /[。！？!?」』]$/;
const JP = /[぀-ヿ㐀-鿿]/;
// A line the player translates: two readings agree, it was read surely, or it sits in a block of
// sure lines (the server marks it "beside": a column whose kanji the recognizer half knows).
const sure = (l) => l.agreed || l.score >= 0.75 || !!l.beside;
const NAMING = /なまえ|名前|ネーム|苗字|名字|みょうじ/;      // a prompt asking for a name (or a surname)
const UNKNOWN = /^[【［[]?[?？]{2,}[】］\]]?$/;   // ？？？: who speaks isn't known yet (a name line of its own)
// a name-entry picker: rows of the kana table in order (あいうえお…), which nobody writes in text;
// or its columns, where a game lays the table out the other way (おこそとのほもよろ: Tales of Phantasia)
// (Final Fantasy's has a space between its letters: compared without them)
const ROWS = ["あいうえお", "かきくけこ", "さしすせそ", "たちつてと", "なにぬねの", "はひふへほ", "まみむめも", "らりるれろ",
  "やゆよ", "わをん", "がぎぐげご", "ざじずぜぞ", "だぢづでど", "ばびぶべぼ", "ぱぴぷぺぽ",
  "アイウエオ", "カキクケコ", "サシスセソ", "タチツテト", "ナニヌネノ", "ハヒフヘホ", "マミムメモ", "ラリルレロ",
  "ヤユヨ", "ワヲン", "ガギグゲゴ", "ザジズゼゾ", "ダヂヅデド", "バビブベボ", "パピプペポ",
  "あかさたなはまやらわ", "いきしちにひみり", "うくすつぬふむゆる", "えけせてねへめれ", "おこそとのほもよろを",
  "アカサタナハマヤラワ", "イキシチニヒミリ", "ウクスツヌフムユル", "エケセテネヘメレ", "オコソトノホモヨロヲ"];
const runs = (n) => new RegExp([...new Set(ROWS.flatMap((r) => [...Array(r.length - n + 1).keys()].map((i) => r.slice(i, i + n))))].join("|"));
const RUN2 = runs(2), RUN3 = runs(3), RUN4 = runs(4);
const tight = (t) => t.replace(/\s/g, "");
const run = (re, l) => re.test(tight(l.text));
// a kanji table to name someone with, in the standard (JIS) order (With You's: 亜阿哀挨葵茜悪…):
// five of a line's kanji or more in that order, close together
const JIS = "亜唖娃阿哀愛挨姶逢葵茜穐悪握渥旭葦芦鯵梓圧斡扱宛姐虻飴絢綾鮎或粟袷安庵按暗案闇鞍杏以伊位依偉囲夷委威尉惟意慰易椅為畏異移維緯胃萎衣謂違遺医井亥域育郁磯一壱溢逸稲茨芋鰯允印咽員因姻引飲淫胤蔭院陰隠韻吋右宇烏羽迂雨卯鵜窺丑碓臼渦嘘唄欝蔚鰻姥厩浦瓜閏噂云運雲";
const kanjiTable = (l) => {
  let best = 0, chain = 0, prev = -1;
  for (const ch of l.text) {
    const i = JIS.indexOf(ch);
    if (i < 0) continue;
    chain = i > prev && i - prev <= 8 && prev >= 0 ? chain + 1 : 1;
    prev = i; best = Math.max(best, chain);
  }
  return best >= 5;
};
const picker = (b) => b.lines.some((l) => run(RUN4, l) || kanjiTable(l)) || b.lines.filter((l) => run(RUN3, l)).length >= 2;
// with a picker on screen, its other rows (a letter misread, the run broken) go too
const pickerRow = (b) => b.lines.every((l) => run(RUN2, l) && !/[、。！？!?]/.test(l.text));
// a line asking for a name (なまえをいれてください), not a sentence about one
// (an ！ or ？ ending it is still a prompt: 苗字を教えて！, なまえは？)
const promptLine = (l) => NAMING.test(l.text) && l.text.trim().length <= 16 && !/[、。]|[！？!?](?!$)/.test(l.text.trim());
// a name-entry screen: a letter table on it
const namingScreen = (lines) => lines.some((l) => run(RUN4, l) || kanjiTable(l)) || lines.filter((l) => run(RUN3, l)).length >= 2;
// a text as compared with the English asked for: no spaces, brackets or colons (a speaker's
// 【少女】 is asked for as 少女：)
const bare = (t) => t.replace(/[\s【】［］[\]「」『』（）()：:]/g, "");

export class ScreenText {
  /**
   * gm: EmulatorJS's gameManager; canvas: the overlay (sized by the player over the picture).
   * read(png): the server's lines {w, h, lines}; translate(text): its English.
   */
  constructor(gm, canvas, { read, translate, onChange = () => {}, report = null, hold = null }) {
    this.gm = gm;
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.read = read;
    this.translate = translate;
    this.onChange = onChange;
    this.hold = hold;              // catching up: the game waits for new English (hold(true) / hold(false))
    this.report = report;          // report(reason, png, detail): Japanese on screen that wasn't translated (textlog.py)
    this.misses = new Map();       // untranslated Japanese -> readings in a row it stayed so
    this.reported = new Set();
    this.small = document.createElement("canvas");
    this.small.width = FW; this.small.height = FH;
    this.sctx = this.small.getContext("2d", { willReadFrequently: true });
    this.prev = null;              // the last look
    this.changes = [];             // the last BUSY looks: which cells changed (Uint8Array each)
    this.busyCells = new Uint8Array(FW * FH);   // how many of those changed each cell
    this.same = 0;                 // looks in a row the same as the one before
    this.moving = 0;               // looks since the screen was last read
    this.readAt = null;            // the look the last reading was of
    this.busy = false;
    this.settled = new Set();      // Japanese whose English came back (asked for before: no pause next time)
    this.shown = [];               // boxes on screen: { rect (0..1), lines, en, bg, fg, at (look), until (catching up) }
    this.lost = 0;                 // readings in a row whose box the game had moved on from
    this.catchUp = globalThis.__rcadeCatchUp ?? false;   // (see LOST_TO_CATCH_UP; tests can start with it)
    this.queue = [];               // catching up: English waiting for the box before it to have been read
    this.cache = new Map();        // Japanese -> English
    this.early = new Map();        // the same, asked for a box read only once so far (english(b, true))
    this.caption = "";
    this.up = 0;                   // looks in a row the picture moved up
    this.sinceUp = 99;             // looks since it last did
    this.crawlSeen = [];           // lines of the crawl already taken (as read)
    this.crawlBuf = [];            // lines taken, not yet translated: { reads: [{ t, s }], tick } (each time it was read)
    this.crawlTick = 0;
    this.crawlEn = [];             // the last English of the crawl, for the caption
    this.crawlCaption = "";
    this.error = null;
    this.quickMs = globalThis.__rcadeQuickMs ?? QUICK_MS;   // (tests compare with 0: off)
    this.timer = setInterval(() => requestAnimationFrame(() => this.look()), STEP);
  }

  destroy() {
    if (this.holdT) this.resume();
    this.toCore(null);
    clearInterval(this.timer);
    clearInterval(this.pager);
    clearTimeout(this.soon);
    clearTimeout(this.quickT);
    this.dead = true;
    this.clear();
  }

  source() {
    return document.querySelector("#game canvas");
  }

  /**
   * The core's own last frame (before the English and the shader): { u8, ptr, w, h, pitch, fmt },
   * fmt RetroArch's (0 0RGB1555, 1 XRGB8888, 2 RGB565). Null for a core without it, or one that
   * draws with the GPU (it hands over no pixels).
   */
  coreFrame() {
    const M = this.gm?.Module;
    if (!M || typeof M._rcade_frame_info !== "function") return null;
    const [ptr, w, h, pitch, fmt] = new Uint32Array(M.HEAPU8.buffer, M._rcade_frame_info(), 5);
    if (!ptr || ptr === 0xffffffff || !w || !h || fmt > 2) return null;
    // (a frame the core describes past its memory, or rows narrower than the picture, as Saturn's
    // between modes: the canvas instead)
    if (pitch < w * (fmt === 1 ? 4 : 2) || ptr + pitch * h > M.HEAPU8.length) return null;
    return { u8: M.HEAPU8, ptr, w, h, pitch, fmt };
  }

  /** The picture now as a PNG: the core's own frame, made a PNG by the browser off the main thread
   *  (the same pixels RetroArch's screenshot has). Without one, EmulatorJS's screenshot: RetroArch
   *  encodes that inside a game frame (a dropped frame on a slow phone) and it's then polled for. */
  async capture() {
    const f = typeof OffscreenCanvas === "function" && this.coreFrame();
    if (f) {
      try {
        const { u8, ptr, w, h, pitch, fmt } = f;
        const img = new ImageData(w, h), d = new Uint32Array(img.data.buffer), dv = new DataView(u8.buffer, ptr, pitch * h);
        // (5 and 6 bits widened as RetroArch does: the top bits repeated below)
        for (let y = 0, i = 0; y < h; y++) for (let x = 0; x < w; x++, i++) {
          let r, g, b;
          if (fmt === 1) { const v = dv.getUint32(y * pitch + x * 4, true); r = v >> 16 & 255; g = v >> 8 & 255; b = v & 255; }
          else {
            const v = dv.getUint16(y * pitch + x * 2, true);
            if (fmt === 2) { r = v >> 11; g = v >> 5 & 63; b = v & 31; g = g << 2 | g >> 4; }
            else { r = v >> 10 & 31; g = v >> 5 & 31; b = v & 31; g = g << 3 | g >> 2; }
            r = r << 3 | r >> 2; b = b << 3 | b >> 2;
          }
          d[i] = 0xff000000 | b << 16 | g << 8 | r;
        }
        const c = new OffscreenCanvas(w, h);
        c.getContext("2d").putImageData(img, 0, 0);
        return new Uint8Array(await (await c.convertToBlob({ type: "image/png" })).arrayBuffer());
      } catch { /* (the screenshot instead) */ }
    }
    return Promise.race([this.gm.screenshot(), new Promise((r) => setTimeout(() => r(null), 800))]);
  }

  /** The picture now, 64 x 48 gray (null when it can't be seen). */
  sample() {
    if (this.gm?.nativeThumb) return this.gm.nativeThumb();   // (the desktop app's engine)
    const f = this.coreFrame();
    if (f) return ScreenText.sampleFrame(f);
    const src = this.source();
    if (!src || !src.width) return null;
    try {
      this.sctx.drawImage(src, 0, 0, FW, FH);
      const d = this.sctx.getImageData(0, 0, FW, FH).data, out = new Uint8Array(FW * FH);
      let any = 0;
      for (let i = 0, j = 0; j < out.length; i += 4, j++) { out[j] = (d[i] * 3 + d[i + 1] * 6 + d[i + 2]) / 10; any |= d[i + 3]; }
      return any ? out : null;
    } catch { return null; }
  }

  /** The English into the core's translation layer (null: none), laid over its picture before the shader. */
  toCore(px, W, H) {
    const M = this.gm?.Module;
    if (!M || typeof M._rcade_overlay !== "function") return;
    if (!px) { if (this.ov) { M._rcade_overlay_enable(0); new Uint32Array(M.HEAPU8.buffer, this.ov.ptr, this.ov.n).fill(0); } return; }
    if (!this.ov || this.ov.W !== W || this.ov.H !== H) this.ov = { ptr: M._rcade_overlay(W, H), W, H, n: W * H };
    if (!this.ov.ptr) return;
    new Uint32Array(M.HEAPU8.buffer, this.ov.ptr, this.ov.n).set(px);
    M._rcade_overlay_enable(1);
  }

  /** A core frame shrunk to 64 x 48 gray, each cell the average of its pixels. */
  static sampleFrame({ u8, ptr, w, h, pitch, fmt }) {
    const sum = new Uint32Array(FW * FH), n = new Uint32Array(FW * FH), out = new Uint8Array(FW * FH);
    const dv = new DataView(u8.buffer, ptr, pitch * h);
    // a big frame (PlayStation's 640 x 480, a hi-res Super Famicom screen) is looked at every
    // other pixel, still 4 x 4 or more to a cell: a quarter of the work, where a slow phone
    // spent ~8 ms a look on it. Frames up to 512 wide are looked at whole, as before
    const sx = Math.max(1, Math.floor(w / FW / 4)), sy = Math.max(1, Math.floor(h / FH / 4));
    for (let y = 0; y < h; y += sy) {
      const cy = ((y * FH) / h | 0) * FW;
      for (let x = 0; x < w; x += sx) {
        let r, g, b;
        if (fmt === 1) { const v = dv.getUint32(y * pitch + x * 4, true); r = v >> 16 & 255; g = v >> 8 & 255; b = v & 255; }
        else {
          const v = dv.getUint16(y * pitch + x * 2, true);
          if (fmt === 2) { r = (v >> 11) << 3; g = (v >> 5 & 63) << 2; b = (v & 31) << 3; }
          else { r = (v >> 10 & 31) << 3; g = (v >> 5 & 31) << 3; b = (v & 31) << 3; }
        }
        const c = cy + ((x * FW) / w | 0);
        sum[c] += (r * 3 + g * 6 + b) / 10; n[c]++;
      }
    }
    for (let i = 0; i < out.length; i++) out[i] = n[i] ? sum[i] / n[i] : 0;
    return out;
  }

  /** Cells that differ between two looks, inside a part of the picture (0..1) or all of it;
   * skip: cells to leave out (animation that never stops). */
  static diff(a, b, r, skip) {
    const x0 = r ? Math.floor(r.x0 * FW) : 0, x1 = r ? Math.ceil(r.x1 * FW) : FW;
    const y0 = r ? Math.floor(r.y0 * FH) : 0, y1 = r ? Math.ceil(r.y1 * FH) : FH;
    let n = 0, all = 0;
    for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) {
      const i = y * FW + x;
      if (skip && skip[i] >= BUSY_MIN) continue;
      all++; if (Math.abs(a[i] - b[i]) > 10) n++;
    }
    return { n, all: Math.max(1, all) };
  }

  /**
   * How many cells the picture moved up from b to a (0: it didn't). Most of what changed must
   * be explained by the picture one to eleven cells lower a moment ago, and what changed must
   * reach over most of the screen's height (a dialogue box scrolling is a part of it).
   */
  static shift(a, b) {
    let changed = 0;
    for (let i = 0; i < a.length; i++) if (Math.abs(a[i] - b[i]) > 10) changed++;
    if (changed < 8) return 0;
    // (a move of a cell and a bit blurs the small picture: either whole number of cells will do)
    const moved = (i, dy) => Math.abs(a[i] - b[i]) > 10 && Math.min(Math.abs(a[i] - b[i + dy * FW]), Math.abs(a[i] - b[i + (dy + 1) * FW])) <= 24;
    let best = 0, bestN = 0;
    for (let dy = 1; dy <= 10; dy++) {
      let n = 0;
      for (let i = 0; i < a.length - (dy + 1) * FW; i++) if (moved(i, dy)) n++;
      if (n > bestN) { bestN = n; best = dy; }
    }
    if (bestN < changed * 0.6) return 0;
    // what moved (not whatever else changed, a character walking about) must reach over most of
    // the screen's height: a dialogue box scrolling is a part of it
    let top = FH, bottom = -1, left = FW, right = -1;
    for (let i = 0; i < a.length - (best + 1) * FW; i++) if (moved(i, best)) {
      const y = (i / FW) | 0, x = i % FW;
      if (y < top) top = y; if (y > bottom) bottom = y; if (x < left) left = x; if (x > right) right = x;
    }
    ScreenText.moved = { x0: left / FW, y0: top / FH, x1: (right + 1) / FW, y1: (bottom + 1) / FH };
    return bottom - top + 1 >= FH * CRAWL_TALL ? best : 0;
  }

  /** Keeps count of which cells keep changing (water, a flame, characters walking about). */
  note(now) {
    const ch = new Uint8Array(FW * FH), p = this.noted;
    if (p) for (let i = 0; i < ch.length; i++) if (Math.abs(now[i] - p[i]) > 10) ch[i] = 1;
    this.noted = now;
    this.changes.push(ch);
    for (let i = 0; i < ch.length; i++) this.busyCells[i] += ch[i];
    if (this.changes.length > BUSY) {
      const old = this.changes.shift();
      for (let i = 0; i < old.length; i++) this.busyCells[i] -= old[i];
    }
  }

  look() {
    if (this.dead) return;
    const now = this.sample();
    if (!now) return;
    // still: nothing changed but the animation that never stops (a blinking arrow is a cell or two)
    const still = this.prev && ScreenText.diff(now, this.prev, null, this.busyCells).n <= 3;
    // a text box's own part of the picture changed since the last reading and has settled
    // again (its next text printed), whatever the rest of the screen does
    const last = this.prev;
    const settled = last && (this.textRects || []).some((r) =>
      (!this.readAt || ScreenText.diff(now, this.readAt, r).n > 2) && ScreenText.diff(now, last, r).n <= 1);
    // (all of what moved inside a text box already read: that box scrolling its lines up, not a
    // crawl, which runs past any box it was read in)
    const m = 2 / FH;
    const up = this.prev && ScreenText.shift(now, this.prev) && !(this.textRects || []).some((r) => { const o = ScreenText.moved;
      return o.x0 >= r.x0 - m && o.x1 <= r.x1 + m && o.y0 >= r.y0 - m && o.y1 <= r.y1 + m; }) ? 1 : 0;
    const moved = this.prev && ScreenText.diff(now, this.prev).n > 3;   // (animation included)
    this.up = up ? this.up + 1 : 0;
    if (up) {                                  // where it moved, over the looks it kept moving
      const o = ScreenText.moved, a = this.up > 1 && this.upArea;
      this.upArea = a ? { x0: Math.min(a.x0, o.x0), y0: Math.min(a.y0, o.y0), x1: Math.max(a.x1, o.x1), y1: Math.max(a.y1, o.y1) } : { ...o };
    }
    this.sinceUp = up ? 0 : this.sinceUp + 1;
    if (this.crawlHold > 0) this.crawlHold--;
    this.note(now);
    this.same = still ? this.same + 1 : 0;
    this.prev = now;
    this.moving++;
    // text still printing in a box read before: a quick look a quarter second on reads it as soon
    // as it stops (the next look would see it stopped only a half to a whole second after)
    // (cells that keep changing, a blinking "next" arrow, aren't printing)
    if (this.quickMs && !this.crawling && last && (this.textRects || []).some((r) => ScreenText.diff(now, last, r, this.busyCells).n > 1)) this.quickSoon(now);
    // English whose box changed underneath goes
    if (this.shown.length) {
      const t = Date.now();
      // (catching up, late English stays its while for reading, but only while its window does:
      // when the game closes the window, the English goes with it)
      const keep = this.shown.filter((b) => (this.catchUp && b.until > t && this.windowStays(now, b)) || this.unchanged(now, b));
      if (keep.length !== this.shown.length) { this.shown = keep; this.draw(); }
    }
    if (this.queue.length) this.pump();
    if (this.busy || Date.now() < (this.restUntil || 0)) return;
    // text crawling up the screen: seen moving up in the small picture, or in the readings
    if (this.noCrawl > 0) { this.noCrawl--; if (!this.crawling) this.up = 0; }
    if (this.up >= CRAWL || (this.crawling && (this.sinceUp <= 2 || this.crawlHold > 0))) {
      if (!this.crawling) {
        this.crawling = true; this.moving = CRAWL_EVERY; this.crawlStarts = (this.crawlStarts || 0) + 1;
        this.crawlArea = { ...this.upArea }; this.crawlTook = 0; this.crawlLast = null;   // its lines must be where it moved
      }
      if (this.moving >= CRAWL_EVERY) this.crawlRead();
      return;
    }
    if (this.crawling) { this.crawling = false; this.crawlFlush(true); }
    if (this.crawlCaption && this.sinceUp > CRAWL_GONE) { this.crawlCaption = ""; this.crawlEn = []; this.draw(); }
    const fresh = !this.readAt || ScreenText.diff(now, this.readAt, null, this.busyCells).n > 3;
    // (a long box read once waits to be read the same again: as soon as the screen holds still
    // for a look, so its English comes half a second sooner)
    const confirm = this.unfinished?.size && this.same >= 1;
    const need = this.catchUp ? 1 : STILL;
    if ((fresh && (this.same >= need || this.moving >= RESTLESS || confirm)) || (settled && this.moving >= (this.catchUp ? 1 : 2))) this.go(now, moved);
  }

  quickSoon(now) {
    this.quickPrev = now;
    clearTimeout(this.quickT);
    this.quickT = setTimeout(() => requestAnimationFrame(() => this.quickLook()), this.quickMs);
  }

  /** A look between two looks, at the text boxes only: still printing, another one soon; stopped
   *  (and not read like this yet), read now. Nothing the looks keep count of changes. */
  quickLook() {
    if (this.dead || this.busy || this.crawling || Date.now() < (this.restUntil || 0)) return;
    const now = this.sample(), before = this.quickPrev;
    if (!now || !before) return;
    const rects = this.textRects || [];
    if (rects.some((r) => ScreenText.diff(now, before, r, this.busyCells).n > 1)) return this.quickSoon(now);
    if (rects.some((r) => !this.readAt || ScreenText.diff(now, this.readAt, r).n > 2))
      this.go(now, ScreenText.diff(now, before).n > 3);
  }

  async go(at, moving) {
    let held = false;
    this.busy = true;
    this.moving = 0;
    this.readAt = at;
    try {
      const png = await this.capture();
      if (!png || this.dead) return;
      const res = await this.read(png);
      if (this.dead || !res?.lines) return;
      this.lastShot = { png, res };
      // the same lines higher up than in the last reading, the picture still moving, twice in
      // a row: a crawl (a dialogue box scrolls up a line once and stops: not twice). After the
      // first time, the next reading comes a second later to see
      const lines = ScreenText.crawlLines(res), last = this.lastLines;
      this.lastLines = moving ? lines : null;
      const up = moving && last && ScreenText.movedUp(last, lines);
      if (up && this.upFirst) {
        this.crawling = true;
        this.crawlArea = null; this.crawlTook = 1;
        this.crawlReads = (this.crawlReads || 0) + 1;
        this.crawlHold = CRAWL_HOLD;
        this.crawlLast = lines;
        for (const r of [this.upFirst, last, lines]) this.crawlTake(r.lines, r.h);
        this.upFirst = null;
        this.crawlFlush(false);
        return;
      }
      this.upFirst = up ? last : null;
      if (up) this.moving = RESTLESS - 2;
      const boxes = ScreenText.boxes(res);
      // the screen moved on while it was read: only boxes whose part held still
      const now = this.prev || at;
      const steady = boxes.filter((b) => this.same_(now, at, b.rect));
      // lost: the game moved on from a box while it was read
      this.lost = boxes.length && steady.length < boxes.length ? this.lost + 1 : boxes.length ? 0 : this.lost;
      if (!this.catchUp && this.lost >= LOST_TO_CATCH_UP) { this.catchUp = true; this.onChange?.(null, "catch-up"); }
      const still = this.catchUp ? boxes : steady;
      for (const b of still) b.at = at;
      // watched for their next text. A reading with none (the box blank between two texts, after
      // the button) keeps the last for a while: forgetting them, the next text waited 3 s to be
      // read; kept on, play that changes that part of the screen would be read more often
      if (boxes.length) { this.textRects = boxes.map((b) => b.rect); this.rectsAt = Date.now(); }
      else if (Date.now() - (this.rectsAt || 0) > 10000) this.textRects = [];
      // a long box may still be printing (a part at a time, a pause between) or fading in: it
      // waits for the next reading (the same picture is answered from the server's cache), and
      // is asked for only if it reads the same then. A short one (a menu, a name) goes now
      // (if the screen held still: one read while things moved may be half printed, ああいいは足も)
      const seen = this.unfinished || new Map(), next = new Map(), ready = [];
      for (const b of still) {
        // (a sentence's full stop is no proof: text fading in reads as a full sentence of wrong letters)
        // (the same letters read twice count, whatever spaces each reading saw: さて そろそろ)
        const flat = b.ja.replace(/\s+/g, "");
        const done = (b.ja.length <= 8 && !moving) || this.cache.has(b.ja.replace(/\d+/g, "#")) || seen.has(b.ja)
          || (this.catchUp && !moving)     // (catching up: read once the box stopped printing, and the game then waits)
          || [...seen.keys()].some((k) => sameText(k, b.ja) || k.replace(/\s+/g, "") === flat);
        if (done) ready.push(b); else next.set(b.ja, b);
      }
      // text read once and gone before it read the same again (fast text: an intro scrolling
      // past, a line the game replaces in a second): its fullest reading is translated anyway and
      // shown late, and the reader catches up from then on
      const gone = [...seen.entries()].filter(([ja, b]) => b && typeof b === "object" && !next.has(ja) && !ready.some((r) => sameText(ja, r.ja))
        && !still.some((r) => sameText(ja, r.ja) || bare(r.ja).includes(bare(ja).slice(0, 6))));
      if (gone.length) this.rescue(gone.map(([, b]) => b));
      this.unfinished = next;
      if (next.size) this.readAt = null;           // read again at the next still look, even if nothing moved
      // its English is asked for now, so it's here when the box reads the same again (shown only
      // then): half a second sooner. Only text that ends as finished text does (a box still
      // printing, cut off mid-word, would cost a request for nothing)
      for (const b of still) if (next.has(b.ja) && ENDED.test(b.ja)) this.english(b, true).catch(() => {});
      // catching up: English not known yet, the game waits for it (a known line shows at once)
      // (a line the server translated before comes back in a moment: the game only waits for one
      // that's still on its way after HOLD_GRACE_MS. Pausing first froze every known line for
      // the round trip, half a second each: Magna Braban)
      const asking = Promise.all(ready.map(async (b) => { b.en = await this.english(b); }));
      if (this.catchUp && this.hold && ready.some((b) => !this.settled.has(b.ja))) {
        const quick = await Promise.race([asking.then(() => true, () => true), new Promise((r) => setTimeout(() => r(false), HOLD_GRACE_MS))]);
        if (!quick && !this.dead) held = this.pause();
      }
      await asking;
      for (const b of ready) if (b.en) this.settled.add(b.ja);
      if (this.dead) return;
      const after = this.prev || at;
      if (this.catchUp) { this.late(ready.filter((b) => b.en), held); return; }
      const fresh = ready.filter((b) => b.en && this.same_(after, at, b.rect));
      // English already up stays while its box is unchanged, even when this reading missed it or
      // read it a little differently (it waits to be read the same twice): it goes when its text
      // does, or when new English takes its place
      const over = (a, b) => a.x0 < b.x1 && a.x1 > b.x0 && a.y0 < b.y1 && a.y1 > b.y0;
      this.shown = [...fresh, ...this.shown.filter((o) => !fresh.some((b) => over(o.rect, b.rect)) && this.unchanged(after, o))];
      this.error = null;
      this.draw();
      if (!moving) this.watchMisses(png, res, boxes, ready);
    } catch (e) {
      if (e?.status === 429) { this.restUntil = Date.now() + 8000; this.readAt = null; return; }   // too many screens: a pause, quietly
      this.error = e;
      this.onChange(e);
    } finally {
      if (held || this.held) this.resume();
      this.busy = false;
      // a box waiting to be read the same again: the next look comes soon, not at the next step
      if (this.unfinished?.size && !this.dead) { clearTimeout(this.soon); this.soon = setTimeout(() => requestAnimationFrame(() => this.look()), CONFIRM_MS); }
    }
  }

  /**
   * Japanese that stays on screen untranslated, three still readings in a row, is reported once
   * (with the picture and what was read): a line read too unsurely to use, or a box that never
   * got its English. What players run into, for fixing the reader.
   */
  watchMisses(png, res, boxes, ready) {
    if (!this.report) return;
    const done = ready.filter((b) => b.en).map((b) => bare(b.ja));
    const naming = namingScreen(res.lines);
    const left = [];
    for (const l of res.lines) {
      const t = l.text.trim();
      if (!JP.test(t) || [...t].length < 3) continue;
      if (!l.agreed && l.score < 0.3) continue;    // read out of a picture (Evangelion's 自剪印信德莫萬萬算): not text
      if (naming && !promptLine(l)) continue;      // a name-entry screen's table, the name typed, its commands
      if (done.some((d) => d.includes(bare(uncursor(t)).slice(0, 6)))) continue;
      left.push({ t, why: sure(l) ? "untranslated" : "unsure", score: l.score });
    }
    const next = new Map();
    for (const m of left) next.set(m.t, (this.misses.get(m.t) || 0) + 1);
    this.misses = next;
    const due = left.filter((m) => next.get(m.t) >= 3 && !this.reported.has(m.t));
    if (!due.length) return;
    for (const m of due) this.reported.add(m.t);
    if (this.reported.size > 300) this.reported = new Set([...this.reported].slice(-150));
    const why = due.some((m) => m.why === "unsure") ? "unsure" : "untranslated";
    this.report(why, png, { lines: res.lines, w: res.w, h: res.h, missed: due, boxes: boxes.map((b) => ({ ja: b.ja, en: b.en ?? null })),
      shown: this.shown.map((b) => ({ ja: b.ja, en: b.en })), crawling: !!this.crawling, catchUp: this.catchUp, queued: this.queue.length });
  }

  /** What the reader has now, for a player's report: the last picture read and its lines, and the English shown. */
  snapshot() {
    const r = this.lastShot;
    return { png: r?.png || null, over: this.layerOn ? this.layer : null, detail: { lines: r?.res.lines || [], w: r?.res.w, h: r?.res.h,
      style: this.subtitles ? "subtitles" : "replace",
      shown: this.shown.map((b) => ({ ja: b.ja, en: b.en, rect: [b.x0, b.y0, b.x1, b.y1].map(Math.round), drawn: b.drawn || null })), crawl: this.crawlEn.slice(-6), error: this.error ? String(this.error.message || this.error) : null } };
  }

  /**
   * Is a shown box's part of the picture as it was when it was read? Cells that keep changing
   * (a blinking "next" arrow, a talking face beside the words) don't count, unless they're a
   * good part of the box: then the box's text itself is what changes.
   */
  unchanged(now, b) { return this.same_(now, b.at, b.rect); }

  /** The window round a box still there: the cells just outside its text (the window's paper and
   *  frame) look as they did. New text in the same window changes the inside only; a window
   *  closed changes its frame too. */
  windowStays(now, b) {
    const r = b.rect, at = b.at;
    if (!at) return true;
    const x0 = Math.max(0, Math.floor(r.x0 * FW) - 2), x1 = Math.min(FW, Math.ceil(r.x1 * FW) + 2);
    const y0 = Math.max(0, Math.floor(r.y0 * FH) - 2), y1 = Math.min(FH, Math.ceil(r.y1 * FH) + 2);
    const ix0 = Math.floor(r.x0 * FW), ix1 = Math.ceil(r.x1 * FW), iy0 = Math.floor(r.y0 * FH), iy1 = Math.ceil(r.y1 * FH);
    let n = 0, all = 0;
    for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) {
      if (x >= ix0 && x < ix1 && y >= iy0 && y < iy1) continue;      // (the text itself)
      const i = y * FW + x;
      if (this.busyCells[i] >= BUSY_MIN) continue;
      all++; if (Math.abs(now[i] - at[i]) > 10) n++;
    }
    return !all || n <= all * 0.25;
  }

  /** Catching up: English for boxes the game may have moved on from. Each stays up long enough to
   *  read; English for the same place waits its turn (pump). */
  late(boxes, now = false) {
    const known = (b) => [...this.shown, ...this.queue].some((o) => o.en === b.en);
    if (now) {   // the game waited for it: in its place at once, whatever was there
      const over = (a, b) => a.x0 < b.x1 && a.x1 > b.x0 && a.y0 < b.y1 && a.y1 > b.y0;
      for (const b of boxes) {
        if (known(b)) continue;
        this.queue = this.queue.filter((q) => !over(q.rect, b.rect));
        b.until = Date.now() + Math.min(HOLD_MS[1], Math.max(HOLD_MS[0], b.en.length * HOLD_PER_CHAR));
        this.shown = [b, ...this.shown.filter((o) => !over(o.rect, b.rect))];
      }
      this.error = null;
      this.draw();
      return;
    }
    for (const b of boxes) if (!known(b)) this.queue.push(b);
    if (this.queue.length > QUEUE_MAX) this.queue.splice(0, this.queue.length - QUEUE_MAX);
    this.error = null;
    this.pump();
  }

  /** Fast text gone before it was read twice: the fullest of what was read, translated and shown
   *  late (catching up from now on). One part of a longer text rescued already isn't asked again. */
  rescue(boxes) {
    this.rescued = this.rescued || [];
    const take = boxes.filter((b) => JP.test(b.ja) && bare(b.ja).length >= 4
      && !this.rescued.some((r) => r.includes(bare(b.ja).slice(0, 6)) || bare(b.ja).includes(r.slice(0, 6))));
    if (!take.length) return;
    for (const b of take) this.rescued.push(bare(b.ja));
    if (this.rescued.length > 30) this.rescued.splice(0, this.rescued.length - 30);
    if (!this.catchUp) { this.catchUp = true; this.onChange?.(null, "catch-up"); }
    Promise.all(take.map(async (b) => { try { b.en = await this.english(b); } catch { b.en = null; } }))
      .then(() => { if (!this.dead) this.late(take.filter((b) => b.en)); });
  }

  /** The game waits (catching up), never longer than HOLD_MAX_MS. */
  pause() {
    // (marked held first: EmulatorJS's pause can throw after it has paused, and the game must
    // still be let go as soon as the English is up, not only at HOLD_MAX_MS)
    this.held = true;
    clearTimeout(this.holdT);
    this.holdT = setTimeout(() => this.resume(), HOLD_MAX_MS);
    try { this.hold(true); } catch (e) { console.warn("pause for the translation:", e); }
    return true;
  }

  resume() {
    clearTimeout(this.holdT);
    if (!this.held) return;
    this.held = false;
    try { this.hold?.(false); } catch (e) { console.warn("resume after the translation:", e); }
  }

  pump() {
    const t = Date.now(), over = (a, b) => a.x0 < b.x1 && a.x1 > b.x0 && a.y0 < b.y1 && a.y1 > b.y0;
    let changed = false;
    // in order, but each place by itself: English waiting for the dialogue box doesn't hold up a
    // menu elsewhere (nor anything after it in a place already taken this time round)
    const taken = [];
    this.queue = this.queue.filter((b) => {
      const blocking = this.shown.filter((o) => over(o.rect, b.rect));
      if (taken.some((r) => over(r, b.rect)) || blocking.some((o) => o.until > t)) { taken.push(b.rect); return true; }
      b.until = t + Math.min(HOLD_MS[1], Math.max(HOLD_MS[0], b.en.length * HOLD_PER_CHAR));
      this.shown = [b, ...this.shown.filter((o) => !blocking.includes(o))];
      taken.push(b.rect);
      changed = true;
      return false;
    });
    if (changed) this.draw();
  }

  /** The rectangle r of two looks alike, animation that never stops aside (see unchanged). */
  same_(a, b, r) {
    const all = ScreenText.diff(a, b, r), calm = ScreenText.diff(a, b, r, this.busyCells);
    const d = calm.all >= all.all * 0.75 ? calm : all;
    return d.n <= Math.max(2, d.all * 0.15);
  }

  /** One reading of a crawl: the lines wholly on screen not taken before, in order. */
  async crawlRead() {
    this.busy = true;
    this.moving = 0;
    try {
      const png = await this.capture();
      if (!png || this.dead) return;
      const res = await this.read(png);
      if (this.dead || !res?.lines) return;
      const lines = ScreenText.crawlLines(res), A = this.crawlArea;
      // seen moving in the small picture: only lines where it moved are the crawl (a dialogue box
      // above a scene that scrolls isn't). None there, nothing taken yet: it wasn't text moving
      if (A) {
        lines.lines = lines.lines.filter((l) => { const lh = (l.y1 - l.y0) / res.h, cy = (l.y0 + l.y1) / 2 / res.h;
          return cy >= A.y0 - lh && cy <= A.y1 + lh && l.x0 / res.w < A.x1 && l.x1 / res.w > A.x0; });
      }
      // nothing taken until two readings show its lines moving up (lines that stay put are a box)
      // (motion was seen already: a few lines left at the end of a crawl are enough)
      const prev = this.crawlLast, moved = prev && ScreenText.movedUp(prev, lines, false);
      this.crawlLast = lines;
      if (moved) this.crawlHold = CRAWL_HOLD;
      if (!this.crawlTook) {
        if (!lines.lines.length || (prev && !moved)) {   // not text moving
          this.crawling = false; this.crawlArea = null; this.crawlLast = null; this.up = 0; this.sinceUp = 99; this.crawlHold = 0;
          this.noCrawl = 8;                    // and not again for a few looks (the scene may scroll on)
          this.readAt = null;                  // read it the usual way at the next still look
          return;
        }
        if (!prev) { this.moving = CRAWL_EVERY - 1; return; }   // the first reading: the next look shows whether they move
        this.crawlTake(prev.lines, prev.h);
        this.crawlTook = 1;                    // a crawl, confirmed
      }
      const before = this.crawlBuf.length + this.crawlSeen.length;
      this.crawlTake(lines.lines, res.h);
      this.crawlTook += this.crawlBuf.length + this.crawlSeen.length - before;
      this.crawlFlush(false);
    } catch (e) {
      if (e?.status === 429) { this.restUntil = Date.now() + 8000; return; }
      this.error = e;
      this.onChange(e);
    } finally {
      this.busy = false;
    }
  }

  /** A reading's lines a crawl could hold: rows of Japanese, read surely, top to bottom. */
  static crawlLines(res) {
    return { h: res.h, lines: res.lines.filter((l) => !l.vertical && JP.test(l.text) && sure(l)).sort((a, b) => a.y0 - b.y0) };
  }

  /**
   * Lines of one reading in the next, higher up (and none lower): text moving up the screen.
   * Not when they moved up by just the distance between its lines: a dialogue box scrolling
   * up a line (God Medicine does it with every line it prints); a crawl moves however far
   * its speed takes it.
   */
  static movedUp(a, b, tall = true) {
    const dys = [];
    for (const l of b.lines) {
      const o = a.lines.find((o) => Math.abs(o.x0 - l.x0) <= 4 && near(o.text.trim(), l.text.trim()));
      if (!o) continue;
      if (l.y0 - o.y0 >= 3) return false;
      if (o.y0 - l.y0 >= 3) dys.push(o.y1 - l.y1);
    }
    if (!dys.length) return false;
    const span = Math.max(...b.lines.map((l) => l.y1)) - Math.min(...b.lines.map((l) => l.y0));
    if (tall && span < b.h * CRAWL_TALL) return false;              // a box's worth of lines: a dialogue box
    const dy = dys.sort((x, y) => x - y)[dys.length >> 1];
    const ys = b.lines.map((l) => l.y1).sort((x, y) => x - y), gaps = ys.slice(1).map((y, i) => y - ys[i]).filter((g) => g > 4);
    const pitch = gaps.length ? gaps.sort((x, y) => x - y)[gaps.length >> 1] : 0;
    return !(pitch && Math.abs(dy - pitch) <= 2);
  }

  /** The crawl's lines wholly on screen and not taken before, in order. */
  crawlTake(lines, h) {
    const tick = ++this.crawlTick;
    for (const l of lines) {
      const lh = l.y1 - l.y0, t = l.text.trim();
      if (l.y0 < lh * 0.5 || l.y1 > h - lh * 0.5) continue;      // coming on or going off: a later look
      // a line read again as it moves up: another reading of it, to vote on its letters
      const e = this.crawlBuf.find((e) => near(vote(e.reads), t));
      if (e) { e.reads.push({ t, s: l.score || 0 }); e.tick = tick; continue; }
      if (this.crawlSeen.some((k) => near(k, t))) continue;
      this.crawlSeen.push(t);
      if (this.crawlSeen.length > 60) this.crawlSeen.shift();
      this.crawlBuf.push({ reads: [{ t, s: l.score || 0 }], tick });
    }
  }

  /** The crawl's lines up to a sentence's end (all of them, at its end) to English, in the caption. */
  async crawlFlush(all) {
    const text = this.crawlBuf.map((e) => vote(e.reads));
    let n = all ? text.length : 0;
    if (!all) for (let i = text.length - 1; i >= 0; i--) if (SENTENCE_END.test(text[i])) { n = i + 1; break; }
    if (!all && !n && text.length >= 5) n = text.length;   // a long run without a full stop
    if (!n) return;
    // each line read three times (or gone up off the screen) first: a letter misread once is
    // outvoted (Evangelion's intro: 兵爵, 兵署 and 兵器 for one word); about a second later
    if (!all && this.crawlBuf.slice(0, n).some((e) => e.reads.length < 3 && e.tick === this.crawlTick)) return;
    this.crawlBuf.splice(0, n);
    for (const t of text.slice(0, n)) if (!this.crawlSeen.includes(t)) this.crawlSeen.push(t);
    const ja = text.slice(0, n).join("");
    try {
      const en = await this.translate(ja, false, this.lastAsked || "");
      this.lastAsked = ja;
      if (this.dead) return;
      this.crawlEn = [...this.crawlEn, en].slice(-2);
      this.crawlCaption = this.crawlEn.join(" ");
      this.draw();
    } catch (e) {
      if (e?.status !== 429) { this.error = e; this.onChange(e); }
    }
  }

  /**
   * A box's English. Text that differs from one already asked only in its numbers (a counter,
   * hit points, money) reuses that English with the new numbers, when its numbers came through.
   */
  async english(b, early = false) {
    const nums = b.ja.match(/\d+/g) || [], key = b.ja.replace(/\d+/g, "#");
    if (early) {
      // asked for before the box is sure (read once): kept apart, so it doesn't count as read
      // the same twice, and isn't the context of the next request until it's used
      const flat = key.replace(/\s+/g, "");
      if (this.cache.has(key) || [...this.early.keys()].some((k) => k.replace(/\s+/g, "") === flat)) return;
      const p = this.translate(b.ja, b.menu || (b.lines.length === 1 && b.ja.length <= 8), this.lastAsked || "").then((en) => ({ en, nums }));
      this.early.set(key, p.catch((e) => { this.early.delete(key); throw e; }));
      if (this.early.size > 40) this.early.delete(this.early.keys().next().value);
      return;
    }
    if (!this.cache.has(key) && !this.early.has(key)) {
      // (confirmed by a reading with other spaces, the same letters: that one's English)
      const flat = key.replace(/\s+/g, "");
      for (const [k, p] of this.early) if (k.replace(/\s+/g, "") === flat) { this.early.delete(k); this.early.set(key, p); break; }
    }
    if (!this.cache.has(key) && this.early.has(key)) {
      this.cache.set(key, this.early.get(key)); this.early.delete(key); this.lastAsked = b.ja;
    }
    if (!this.cache.has(key)) {
      // the box asked for before it goes along as context: a sentence often runs on from one
      // box to the next, or a line scrolls up and the next is added under it
      // (an option of a menu: its options go along, as the Famicom reader's do)
      const p = this.translate(b.ja, b.menu || (b.lines.length === 1 && b.ja.length <= 8), this.lastAsked || "").then((en) => ({ en, nums }));
      this.lastAsked = b.ja;
      this.cache.set(key, p.catch((e) => { this.cache.delete(key); throw e; }));
      if (this.cache.size > 400) this.cache.delete(this.cache.keys().next().value);
    }
    const got = await this.cache.get(key);
    if (got.nums.join() === nums.join()) return got.en;
    const seen = got.en.match(/\d+/g) || [];
    if (seen.join() !== got.nums.join()) {                     // its numbers moved about: ask for this one
      this.cache.delete(key);
      const en = await this.translate(b.ja, b.menu || false, this.lastAsked || "");
      this.cache.set(key, Promise.resolve({ en, nums }));
      return en;
    }
    let k = 0;
    return got.en.replace(/\d+/g, () => nums[k++]);
  }

  /** The server's lines as boxes of text: lines close together and overlapping, in order. */
  static boxes(res) {
    const W = res.w, H = res.h;
    const lines = res.lines.filter((l) => (JP.test(l.text) || UNKNOWN.test(l.text.trim())) && sure(l))
      .map((l) => ({ ...l, cursor: CURSOR.test(l.text), text: uncursor(l.text) }));
    const boxes = [];
    // rows top to bottom; columns (written top to bottom) right to left
    for (const l of lines.filter((l) => !l.vertical).sort((a, b) => a.y0 - b.y0)) {
      const h = l.y1 - l.y0;
      const b = boxes.find((b) => {
        const last = b.lines[b.lines.length - 1];
        const gap = l.y0 - last.y1, lh = Math.max(h, last.y1 - last.y0);
        return !b.vertical && l.x0 < b.x1 && l.x1 > b.x0
          && (l.panel == null || last.panel == null || l.panel === last.panel)      // (a frame between them: two windows)
          && (gap <= lh * 0.9
          // a sentence going on down widely spaced lines (Clock Tower's opening: 孤児院にて / 養育されていた少女、)
          // (a long line: short ones spaced so are a menu, はじめから / つづきから)
          || (gap <= lh * 3.2 && Math.abs(l.x0 - last.x0) <= 3 && last.text.trim().length >= 8 && !/[。！？!?」』…‥]$/.test(last.text.trim())));
      });
      if (b) { b.lines.push(l); b.x0 = Math.min(b.x0, l.x0); b.x1 = Math.max(b.x1, l.x1); b.y1 = Math.max(b.y1, l.y1); }
      else boxes.push({ lines: [l], x0: l.x0, y0: l.y0, x1: l.x1, y1: l.y1 });
    }
    for (const l of lines.filter((l) => l.vertical).sort((a, b) => b.x1 - a.x1)) {
      const w = l.x1 - l.x0;
      const b = boxes.find((b) => {
        const last = b.lines[b.lines.length - 1];
        return b.vertical && last.x0 - l.x1 <= Math.max(w, last.x1 - last.x0) * 0.9 && l.y0 < b.y1 && l.y1 > b.y0;
      });
      if (b) { b.lines.push(l); b.x0 = Math.min(b.x0, l.x0); b.y0 = Math.min(b.y0, l.y0); b.y1 = Math.max(b.y1, l.y1); }
      else boxes.push({ vertical: true, lines: [l], x0: l.x0, y0: l.y0, x1: l.x1, y1: l.y1 });
    }
    // a menu read as one box (Dark Hunter's ◆ 新しく始める / 続きから始める, a line apart): each
    // option on its own, translated as a command, its English on its own row
    for (let i = boxes.length - 1; i >= 0; i--) {
      if (!menuBox(boxes[i])) continue;
      const options = boxes[i].lines.map((l) => l.text.trim());      // (the menu goes along with each: きゃくぶパーツ beside あたまパーツ is a leg)
      boxes.splice(i, 1, ...boxes[i].lines.map((l) => ({ lines: [l], x0: l.x0, y0: l.y0, x1: l.x1, y1: l.y1, menu: options })));
    }
    return boxes
      .map((b) => ({ ...b, ja: joinBox(b.lines), bg: b.lines[0].bg, fg: b.lines[0].fg,
        rect: { x0: b.x0 / W, y0: b.y0 / H, x1: b.x1 / W, y1: b.y1 / H }, W, H }))
      // one window holding the prompt and the letter table (Dragon Quest VI's): the prompt
      // (or the prompt in a box with the name typed above it and table rows under it: DQ6's
      // ぼうけんのしょ / なまえをいれてください / はひほ)
      .map((b) => {
        const p = (picker(b) || namingScreen(res.lines)) && b.lines.find(promptLine);
        return p ? { ...b, lines: [p], ja: p.text.trim(), y0: p.y0, y1: p.y1, rect: { ...b.rect, y0: p.y0 / H, y1: p.y1 / H } } : b;
      })
      .filter((b, _, all) => JP.test(b.ja) && !picker(b) && !(all.some(picker) && pickerRow(b)))   // not text to translate
      // a name-entry screen (its prompt, or a letter table): only the prompt. The rest is the
      // name being typed (changing with every letter: ぼうけんのしょああかか), bits of the table,
      // its commands (もどる, おわる)
      .filter((b, _, all) => {
        const prompt = (x) => promptLine(x.lines[0]);
        const naming = all.some(prompt) || boxes.some(picker);
        // (a sentence of its own: one line long enough, not a box of the table's bits joined)
        return !naming || prompt(b) || b.lines.some((l) => l.text.trim().length > 14) || /[、。！？!?」』]/.test(b.ja);
      })
      // naming someone (a letter table on screen, or the box asks for a name): the prompt's
      // first line only (the name being written under it changes with every letter)
      .map((b) => b.lines.length > 1 && (res.lines.some((l) => run(RUN4, l)) || NAMING.test(b.lines[0].text))
        ? { ...b, lines: [b.lines[0]], ja: b.lines[0].text.trim(), y1: b.lines[0].y1,
          rect: { ...b.rect, y1: b.lines[0].y1 / H } } : b);
  }

  clear() {
    clearInterval(this.pager); this.pager = null;
    this.toCore(null);
    const c = this.canvas;
    this.ctx.clearRect(0, 0, c.width, c.height);
    if (this.caption) { this.caption = ""; this.onChange(); }
  }

  /**
   * The English over each box, the way the game would print it: our pixel font (pixelfont.js,
   * the Famicom's) at the game's own resolution, in the box's own colors, twice or three
   * times as big for a game whose letters are, then enlarged with the picture, crisp. With a
   * Game Boy shader on, the colors go through the shader's greens (tint). Too long for its box
   * even at 1x: a page at a time, turning every few seconds. As subtitles
   * (the player's choice) nothing is drawn: the English goes in the caption.
   */
  draw() {
    const c = this.canvas, g = this.ctx;
    const r = c.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
    const cw = Math.max(1, Math.round(r.width * dpr)), ch = Math.max(1, Math.round(r.height * dpr));
    if (c.width !== cw || c.height !== ch) { c.width = cw; c.height = ch; }
    g.clearRect(0, 0, cw, ch);
    let caption = "", paging = false;
    if (this.subtitles) {                                // the Japanese stays; the English, top to bottom, under it
      caption = [...this.shown].sort((a, b) => a.y0 - b.y0).map((b) => b.en).join("\n");
      this.toCore(null);
      this.layerOn = false;
    } else if (this.shown.length) {
      const W = this.shown[0].W, H = this.shown[0].H;
      const layer = this.layer ||= document.createElement("canvas");
      if (layer.width !== W || layer.height !== H) { layer.width = W; layer.height = H; }
      const lg = layer.getContext("2d"), img = lg.createImageData(W, H), px = new Uint32Array(img.data.buffer);
      // in the core's picture when it can (under the shader, which colors it), else over it
      const f = !this.noCore && this.coreFrame(), core = f && f.w === W && f.h === H && typeof this.gm.Module._rcade_overlay === "function";
      const tint = (!core && this.tint) || ((v) => v);
      const rgba = (v) => { const t = tint(v); return (255 << 24 | t[2] << 16 | t[1] << 8 | t[0]) >>> 0; };
      for (const b of this.shown) {
        const bg = rgba(b.bg), fg = rgba(b.fg);
        // a pixel round its letters, but not onto the window's frame: only on the paper the
        // server saw round its lines (room)
        const rooms = b.lines.map((l) => l.room).filter(Boolean);
        const rx0 = rooms.length ? Math.min(...rooms.map((r) => r[0])) : 0, ry0 = rooms.length ? Math.min(...rooms.map((r) => r[1])) : 0;
        const rx1 = rooms.length ? Math.max(...rooms.map((r) => r[2])) : W, ry1 = rooms.length ? Math.max(...rooms.map((r) => r[3])) : H;
        const x0 = Math.max(0, rx0, Math.floor(b.x0) - 1), x1 = Math.min(W, rx1, Math.ceil(b.x1) + 1);
        const y0 = Math.max(0, ry0, Math.floor(b.y0) - 1), y1 = Math.min(H, ry1, Math.ceil(b.y1) + 1);
        for (let y = y0; y < y1; y++) px.fill(bg, y * W + x0, y * W + x1);
        // letters as big as the game's: Famicom-size for an 8-pixel font, 2x for 16 ...
        const size = b.vertical ? b.lines[0].x1 - b.lines[0].x0 : b.lines[0].y1 - b.lines[0].y0;
        let k = Math.max(1, Math.round(size / LINE)), rows, fit;
        for (;; k--) {                                   // smaller until it fits (down to 1x)
          rows = wrap(b.en, Math.floor((x1 - x0 - 2) / k));
          fit = Math.max(1, Math.floor((y1 - y0 - 1) / (LINE * k)));
          if (rows.length <= fit || k === 1) break;
        }
        if (rows.length > fit) {                         // too long even at 1x: a page at a time, in the box
          const pages = Math.ceil(rows.length / fit);
          if (b.pagedFor !== b.en) { b.pagedFor = b.en; b.pageAt = performance.now(); }
          const page = Math.floor((performance.now() - b.pageAt) / PAGE_MS) % pages;
          rows = rows.slice(page * fit, page * fit + fit);
          paging = true;
        }
        // drawn at 1x into a box of its own, then put down k times as big
        const bw = Math.max(1, Math.floor((x1 - x0) / k)), bh = Math.max(1, Math.floor((y1 - y0) / k));
        const small = new Uint32Array(bw * bh);
        const top = Math.max(1, Math.floor((bh - rows.length * LINE) / 2) + 1);
        rows.forEach((t, i) => drawLine(small, bw, bh, t, 1, top + i * LINE, 1));
        b.drawn = { box: [x0, y0, x1, y1], size, scale: k, rows: rows.length, fit, paged: paging };   // (for a player's report)
        for (let y = 0; y < bh * k && y0 + y < y1; y++) {
          for (let x = 0; x < bw * k && x0 + x < x1; x++) if (small[Math.floor(y / k) * bw + Math.floor(x / k)]) px[(y0 + y) * W + x0 + x] = fg;
        }
      }
      lg.putImageData(img, 0, 0);          // (kept either way: a player's report shows it over the picture)
      this.layerOn = true;
      if (core) this.toCore(px, W, H);
      else {
        this.toCore(null);
        g.imageSmoothingEnabled = false;
        g.drawImage(layer, 0, 0, W, H, 0, 0, cw, ch);
      }
    } else { this.toCore(null); this.layerOn = false; }
    caption = [caption, this.crawlCaption].filter(Boolean).join("\n");
    if (caption !== this.caption) { this.caption = caption; this.onChange(); }
    // turn the pages while there are some
    if (paging && !this.pager) this.pager = setInterval(() => this.draw(), 500);
    else if (!paging && this.pager) { clearInterval(this.pager); this.pager = null; }
  }
}

/**
 * A box's lines as one text. A first line that's a speaker's name (short, kanji or katakana
 * only: a line with hiragana in it is a sentence's start; 夏子, 【浩一郎】, ？？？; any
 * short name when the next line opens a quote: あかね / 『ごめん…) goes before the rest as a script
 * writes it, 夏子：これで…, so it's translated as who speaks, not as the first word said.
 */
/** A menu's cursor read as part of its text (>ゲームスタート>エクストラ): not words, and it moves,
 * which would make each place it points a new line to translate. (Not a name's closing bracket,
 * <ピーチ>: only where no opening one came before.) */
const CURSOR = /^\s*[>＞▶►▷▸◆◇☞]/;
/** A box that's a menu: short lines, nothing a sentence has (、。！？ quotes), and a cursor at one
 *  of them, or three or more lined up at the left, none longer than a command. */
function menuBox(b) {
  if (b.vertical || b.lines.length < 2) return false;
  const t = b.lines.map((l) => l.text.trim());
  if (t.some((x) => [...x].length > 10 || /[、。！？!?「」『』…‥]/.test(x))) return false;
  if (b.lines.some((l) => l.cursor)) return true;
  return t.length >= 3 && t.every((x) => [...x].length <= 8) && b.lines.every((l) => Math.abs(l.x0 - b.lines[0].x0) <= 4);
}

function uncursor(t) {
  // (a window's border drawn in letters, Shin Megami Tensei's # at a line's start)
  t = t.replace(/^\s*[>＞▶►▷▸◆◇☞#＃|｜]\s*/, "");
  return /[<〈く＜]/.test(t) ? t : t.replace(/\s*[>＞▶►▷▸]\s*/g, " ").trim();
}

function joinBox(lines) {
  const t = lines.map((l) => l.text.trim());
  // who speaks written inline, ジナ「いつまで… (Chrono Trigger): a 「 read before the name is the
  // window's edge, not the text's
  t[0] = t[0].replace(/^[「『]([ァ-ヿ㐀-鿿々・ー]{1,6})「/, "$1「");
  // who speaks in angle brackets, 〈ピーチ〉マリオ〜〜！ (Super Mario RPG): the OCR reads 〈 as く or <
  const tag = t[0].match(/^[〈<く]\s*([ァ-ヿ㐀-鿿々・ー]{1,6})\s*[〉>]\s*(.*)$/);
  if (tag) {
    const rest = (tag[2] + t.slice(1).join("")).trim();
    if (rest) return tag[1] + (/^[「『（(]/.test(rest) ? "" : "：") + rest;
    t[0] = tag[1];
  }
  if (t.length >= 2) {
    // (a 「 before a name that never closes is the window's edge read as one: 「ジェイガン)
    const name = t[0].replace(/^[【［\[〔《〈<（(]|[】］\]〕》〉>）)：:]$/g, "").replace(/^[「『](?=[ァ-ヿ㐀-鿿々・ー]+$)/, "");
    const unknown = /^[?？]{2,}$/.test(name);
    const quoted = /^[「『]/.test(t[1]);                // the next line opens what's said: this is who says it
    if (unknown || (name.length >= 1 && name.length <= 6 && !/[、。，．！？!?…‥「」『』,.]/.test(name)
        && (quoted || /^[ァ-ヿ㐀-鿿々A-Za-zＡ-Ｚａ-ｚ・ー]+$/.test(name)) && t[1].length > name.length)) {
      const rest = t.slice(1).join("");
      return name + (/^[「『（(]/.test(rest) ? "" : "：") + rest;
    }
  }
  return t.join("");
}

/** One line from its readings: of those of the commonest length, each letter the one most of
 * them have (a tie: the surest reading's); a reading alone where the lengths don't agree. */
function vote(reads) {
  if (reads.length === 1) return reads[0].t;
  const by = [...reads].sort((a, b) => b.s - a.s).map((r) => ({ ...r, c: [...r.t] }));
  const lens = new Map();
  for (const r of by) lens.set(r.c.length, (lens.get(r.c.length) || 0) + 1);
  const L = [...lens.entries()].sort((a, b) => b[1] - a[1])[0];
  const same = by.filter((r) => r.c.length === L[0]);
  if (same.length < 2) return by[0].t;
  let out = "";
  for (let i = 0; i < L[0]; i++) {
    const n = new Map();
    for (const r of same) n.set(r.c[i], (n.get(r.c[i]) || 0) + 1);
    let best = same[0].c[i];
    for (const [ch, k] of n) if (k > n.get(best)) best = ch;
    out += best;
  }
  return out;
}

/** Two readings of one long box the same but for a letter or two in place (既存 / 戦存 on a busy
 * screen): read twice, so it's finished. (Not text still printing: that grows.) */
function sameText(a, b) {
  if (Math.abs(a.length - b.length) > 1 || a.length < 9) return false;
  let p = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i++) {
    const c = [i];
    for (let j = 1; j <= b.length; j++) c.push(Math.min(p[j] + 1, c[j - 1] + 1, p[j - 1] + (a[i - 1] !== b[j - 1])));
    p = c;
  }
  return p[b.length] <= Math.max(1, Math.floor(a.length * 0.08));
}

/** Two readings of one line: the same but for a letter or two (OCR differs a little each time). */
function near(a, b) {
  if (a === b) return true;
  const n = Math.max(a.length, b.length);
  if (Math.abs(a.length - b.length) > n * 0.25) return false;
  let p = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i++) {
    const c = [i];
    for (let j = 1; j <= b.length; j++) c.push(Math.min(p[j] + 1, c[j - 1] + 1, p[j - 1] + (a[i - 1] !== b[j - 1])));
    p = c;
  }
  return p[b.length] <= Math.max(1, Math.floor(n * 0.25));
}
