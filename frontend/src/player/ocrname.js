/**
 * Names a line's tiles from the line read as text by the server's OCR (backend/app/ocr.py).
 *
 * A game's letters sit one per tile, so the letters read line up with the line's letter
 * tiles in order. The OCR may miss a tiny tile (a 。、・), which then stays unnamed; it may
 * not miss a letter. Voicing marks (゛゜) sit either in the tile above the letter, inside the
 * letter's own tile, or in a tile of their own after it.
 *
 * The server reads each line a few ways; a tile is named only when two readings agree on it
 * (or the one reading that fits is sure of itself), so a single misread letter doesn't stick.
 *
 * cells: the line's letter tiles left to right: { key, known, above, n, auto } (known: its name if
 * it has one; above: the key of a mark tile above it, or null; n: its count of ink pixels;
 * auto: its name was learned by a player and nobody checked it).
 *
 * A learned name can be wrong (れ for わ: a misread that two readings once agreed on). When two
 * readings of another line agree on something else for it, it's renamed: "!" + key in the
 * names, which nameReadings passes on only when at least two readings say so.
 */
const FIX = { ".": "。", "．": "。", ",": "、", "，": "、", "·": "・", "•": "・", "･": "・", "-": "ー", "—": "ー", "―": "ー", "一": "ー",
  "｢": "「", "｣": "」" };
const MARK = { "゙": "゛", "゚": "゜", "゛": "゛", "゜": "゜", "ﾞ": "゛", "ﾟ": "゜" };
const SMALL = 10;               // ink pixels: a dot, a comma, a mark. The OCR may miss one of these
const TINY = /^[。、・゛゜ー.,]$/;  // what fits in a tile that small (a dash can be as small as a dot)

// katakana words that games use again and again (menus above all). A reading one letter away
// from exactly one of them is that word: the OCR misread a letter in an unusual font (ステーワス)
const WORDS = new Set(`ステータス セーブ ロード アイテム ゴールド レベル ダメージ コマンド メニュー オプション
 スタート コンティニュー ゲーム ゲームオーバー エンド キャンセル セレクト リセット パスワード データ ファイル サウンド
 ミュージック モード スピード メッセージ メッセージスピード ウィンドウ カーソル ボタン コントローラー
 パーティー パーティ メンバー キャラクター ヒーロー モンスター ボス ドラゴン スライム ゴブリン ゾンビ スケルトン
 ナイト ファイター シーフ モンク ウィザード ソーサラー クレリック ウォーリア ハンター ガード キング クイーン プリンセス
 ソード ナイフ ダガー アックス ハンマー ボウ スピア ロッド ワンド スタッフ シールド アーマー ヘルム ローブ リング ブーツ
 ポーション エリクサー アイテムなし ハーブ ゴールドバー マップ コンパス ランプ ロープ テント ポーション
 ショップ アイテムショップ ギルド ホテル タウン ダンジョン タワー キャッスル ステージ ラウンド エリア ワールド フロア
 ヒット ミス クリティカル ポイント スコア ボーナス アタック ガード ジャンプ ダッシュ パワー スキル マジック スペル
 エネミー ターン バトル ファイト エスケープ ランダム カウンター チェック ストップ スキップ ヘルプ セット チェンジ
 ステータスアップ レベルアップ ハイスコア タイム ライフ エナジー ヘルス マナ`.split(/\s+/).filter(Boolean));
const KATA = /[ァ-ヺー]{4,}/g;

function fixWords(text) {
  return text.replace(KATA, (w) => {
    if (WORDS.has(w)) return w;
    let hit = null;
    for (const c of WORDS) {
      if (c.length !== w.length) continue;
      let d = 0;
      for (let i = 0; i < c.length && d < 2; i++) if (c[i] !== w[i]) d++;
      if (d === 1) { if (hit) return w; hit = c; }        // two words fit: leave it as read
    }
    return hit || w;
  });
}

function units(text) {
  text = fixWords(text.replace(/[\uff01-\uff5e]/g, (c) => String.fromCodePoint(c.codePointAt(0) - 0xfee0)));
  const out = [];
  for (let ch of text.replace(/[\s　]+/g, "")) {
    const c = ch.codePointAt(0);
    if (c >= 0xff01 && c <= 0xff5e) ch = String.fromCodePoint(c - 0xfee0);   // full-width A-Z 0-9 ! ?
    ch = FIX[ch] ?? ch;
    if (/^[a-z]$/.test(ch)) ch = ch.toUpperCase();
    const d = ch.normalize("NFD");
    if (MARK[ch] && out.length && !out.at(-1).mark) { out.at(-1).mark = MARK[ch]; continue; }
    out.push({ base: d[0], mark: MARK[d[1]] || null });
  }
  return out;
}

const voiced = (base, mark) => (base + (mark === "゛" ? "゙" : "゚")).normalize("NFC");

/** A reading made fit to read: full-width letters plain, known words fixed. */
export function cleanReading(text) {
  return fixWords(text.replace(/[\uff01-\uff5e]/g, (c) => String.fromCodePoint(c.codePointAt(0) - 0xfee0))).replace(/[\s\u3000]+/g, " ").trim();
}

/**
 * The reading's letters lined up with the line's tiles, left to right: { cost, pairs: [tile,
 * letter], edits, near } or null. A tile may be skipped freely only if it's tiny; on a hard
 * font (8 pixels high) the OCR also drops or adds a letter now and then: allowed at a cost, a
 * slip or two a line. near: the tiles beside a slip, which the reading names none of.
 */
function align(cells, seq) {
  const N = cells.length, M = seq.length, INF = 1e9, EDIT = 2.5;
  const cost = Array.from({ length: N + 1 }, () => new Float64Array(M + 1).fill(INF));
  const from = Array.from({ length: N + 1 }, () => new Int8Array(M + 1));
  cost[0][0] = 0;
  for (let i = 0; i <= N; i++) for (let j = 0; j <= M; j++) {
    const c0 = cost[i][j];
    if (c0 >= INF) continue;
    if (i < N && cells[i].n <= SMALL && c0 + 1 < cost[i + 1][j]) { cost[i + 1][j] = c0 + 1; from[i + 1][j] = 1; }   // skip a tiny tile
    else if (i < N && c0 + EDIT < cost[i + 1][j]) { cost[i + 1][j] = c0 + EDIT; from[i + 1][j] = 3; }           // a letter the reading dropped
    const add = j < M && TINY.test(seq[j].base) ? 1 : EDIT;
    if (j < M && c0 + add < cost[i][j + 1]) { cost[i][j + 1] = c0 + add; from[i][j + 1] = 4; }                    // one it added
    if (i < N && j < M) {
      const k = cells[i].known, u = seq[j];
      const miss = k !== undefined && k !== u.base && k !== voiced(u.base, u.mark || "゛") && !(u.markTile && k === u.base) ? 3 : 0;
      // a letter in a dot-sized tile, or a dot in a letter-sized one: the reading is lined up wrong
      const size = TINY.test(u.base) ? (cells[i].n > SMALL + 4 && u.base !== "ー" ? 2 : 0) : cells[i].n <= 6 ? 3 : cells[i].n <= SMALL ? 0.5 : 0;
      if (c0 + miss + size < cost[i + 1][j + 1]) { cost[i + 1][j + 1] = c0 + miss + size; from[i + 1][j + 1] = 2; }
    }
  }
  if (cost[N][M] >= INF) return null;
  const pairs = [], near = new Set();
  let edits = 0;
  for (let i = N, j = M; i > 0 || j > 0;) {
    const f = from[i][j];
    if (f === 2) { pairs.push([i - 1, j - 1]); i--; j--; }
    else if (f === 4) { edits++; near.add(i - 1).add(i); j--; }
    else { if (f === 3) { edits++; near.add(i - 2).add(i - 1).add(i); } i--; }
  }
  // more than a slip or two: the reading is of something else
  if (edits > Math.max(1, Math.floor(Math.min(N, M) * 0.2))) return null;
  return { cost: cost[N][M], pairs: pairs.reverse(), edits, near };
}

/** One reading: the names it gives, or null when it doesn't fit the line. */
export function nameLine(cells, text) {
  const us = units(text);
  if (!us.length) return null;
  let best = null;
  for (const own of [false, true]) {          // marks in a tile of their own after the letter, or not
    const seq = [];
    for (const u of us) {
      seq.push(u);
      if (u.mark && own) seq.push({ base: u.mark, mark: null, markTile: true });
    }
    // line the reading up with the tiles, both ways: where a slip could sit in more than one
    // place (dropping す or め from すめ costs the same), only what both agree on is named
    const fwd = align(cells, seq);
    if (!fwd) continue;
    const N = cells.length, M = seq.length;
    const back = align(cells.slice().reverse(), seq.slice().reverse());
    if (!back) continue;
    const twin = new Map(back.pairs.map(([i, j]) => [N - 1 - i, M - 1 - j]));
    const near = new Set([...fwd.near, ...[...back.near].map((x) => N - 1 - x)]);
    const pairs = fwd.pairs.filter(([i, j]) => twin.get(i) === j && !near.has(i));
    if (!best || fwd.cost < best.cost) best = { cost: fwd.cost, seq, pairs };
  }
  if (!best) return null;
  const tiles = {}, clash = new Set();
  const put = (k, v) => { if (tiles[k] !== undefined && tiles[k] !== v) clash.add(k); tiles[k] = v; };
  let agree = 0, differ = 0, learned = 0, relearn = 0;
  for (const [i, j] of best.pairs) {
    const c = best.seq[j], cell = cells[i];
    let name = c.base;
    if (c.mark && !c.markTile) {
      if (cell.above) put(cell.above, c.mark);                        // the mark in the tile above: the letter's own tile is plain
      else if (best.seq[j + 1]?.markTile) name = c.base;              // its own tile after the letter
      else name = voiced(c.base, c.mark);                             // both in one tile
    }
    if (cell.known !== undefined) {
      const same = cell.known === name || cell.known === c.base;
      if (cell.auto) { learned++; if (!same) { relearn++; put("!" + cell.key, name); } else put("=" + cell.key, cell.known); continue; }   // a learned name: the reading checks it
      if (same) agree++; else differ++;
      continue;
    }
    put(cell.key, name);
  }
  for (const k of clash) delete tiles[k];
  // letters already known check the reading: a line misread elsewhere names nothing
  if (differ > Math.floor((agree + differ) * 0.15)) return null;
  // most of the learned names disagreeing: the reading is off, not the names
  if (relearn > Math.max(1, Math.floor(learned * 0.3))) for (const k of Object.keys(tiles)) if (k[0] === "!") delete tiles[k];
  return tiles;
}

/**
 * All the readings of a line: a tile's name when two of them agree, or when only one reading
 * names it (the others skipped it, a small tile they missed) and nothing says otherwise.
 */
export function nameReadings(cells, readings, carry = null) {
  const fits = readings.map((r, way) => ({ way, score: r.score, tiles: r.score >= 0.5 ? nameLine(cells, r.text) : null })).filter((r) => r.tiles);
  const votes = new Map();
  for (const r of fits) for (const [k, v] of Object.entries(r.tiles)) {
    const m = votes.get(k) || new Map();
    const e = m.get(v) || { n: 0, score: 0, ways: [] };
    m.set(v, { n: e.n + 1, score: Math.max(e.score, r.score), ways: [...e.ways, r.way] });
    votes.set(k, m);
  }
  const out = {}, size = new Map(cells.map((c) => [c.key, c.n]));
  for (const [k, m] of votes) {
    const [v, e] = [...m].sort((a, b) => b[1].n - a[1].n)[0];
    if (k[0] === "!") { if (e.n >= 2) out[k.slice(1)] = v; continue; }   // renaming a learned letter: two readings must agree
    if (k[0] === "=") { if (e.n >= 2) out[k] = v; continue; }            // a learned letter two readings confirm (the caller takes these out)
    // (one reading alone names a tile only if it's tiny: a mark the others skipped)
    if (e.n >= 2 || (m.size === 1 && e.score >= 0.75 && (size.get(k) ?? 99) <= SMALL)) { out[k] = v; continue; }
    // one reading here: kept (carry: key -> name -> the ways that read it), and named once
    // another way of reading says the same on another line. (One way misreading a mark the
    // same way on every line, 「 as よ, is no second opinion)
    if (carry && e.n === 1) {
      const c = carry.get(k) || new Map();
      for (const [name, x] of m) c.set(name, new Set([...(c.get(name) || []), ...x.ways]));
      carry.set(k, c);
      const [cv, cw] = [...c].sort((a, b) => b[1].size - a[1].size)[0];
      const rest = Math.max(0, ...[...c].filter(([n]) => n !== cv).map(([, w]) => w.size));
      if (cw.size >= 2 && cw.size > rest) out[k] = cv;
    }
  }
  return out;
}
