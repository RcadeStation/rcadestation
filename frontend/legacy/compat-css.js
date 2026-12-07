// Build-time rewrite of a stylesheet into its "*.compat.css" twin, served only to
// browsers without :where() (Chrome/Samsung Internet engines older than 88; see the
// inline script in index.html). Modern browsers never load it, so nothing here
// can change how the site looks for them.
//
// Old engines drop any declaration or rule they can't parse, so this adds
// fallbacks they can use:
//   :where(.svelte-x)          -> .svelte-x (Svelte's scoping; whole rules were lost)
//   color-mix(X p%, transparent) -> rgba(var(--X-rgb), p)  (compat.js keeps --X-rgb set)
//   min()/max()/clamp()        -> a plain length declared before the original
//   aspect-ratio: R            -> --rc-ar: R, and compat.js sets the height
//   flex gap                   -> child margins under html.rc-nofgap (Chrome < 84)
//   @container (max-width: X)  -> @media (max-width: X + 250px), roughly the sidebar
import postcss from "postcss";

// ---------------------------------------------------------------- value helpers
// Split "a, b(c, d), e" at top-level commas.
function splitArgs(s) {
  const out = [];
  let depth = 0, cur = "";
  for (const ch of s) {
    if (ch === "(") depth++;
    if (ch === ")") depth--;
    if (ch === "," && depth === 0) { out.push(cur.trim()); cur = ""; continue; }
    cur += ch;
  }
  if (cur.trim()) out.push(cur.trim());
  return out;
}

// Replace every call of fn(...) in value (innermost handled by recursion on args).
function mapCalls(value, fn, repl) {
  const re = new RegExp(`(^|[^\\w-])${fn}\\(`, "g");
  let out = "", i = 0, m;
  while ((m = re.exec(value))) {
    const start = m.index + m[1].length, open = start + fn.length;
    let depth = 0, j = open;
    for (; j < value.length; j++) {
      if (value[j] === "(") depth++;
      else if (value[j] === ")" && --depth === 0) break;
    }
    if (j >= value.length) break;
    const inner = value.slice(open + 1, j);
    const r = repl(splitArgs(inner).map((a) => mapCalls(a, fn, repl)));
    if (r == null) continue;
    out += value.slice(i, start) + r;
    i = j + 1;
    re.lastIndex = i;
  }
  return out + value.slice(i);
}

const ABS = /^-?[\d.]+(px|rem|em)$/;
// min/max: prefer a fixed length (the cap or floor the author meant), else the first.
const pick = (args) => args.find((a) => ABS.test(a)) ?? args[0];
// clamp(lo, preferred, hi): the preferred value, unless it needs something we can't keep.
const pickClamp = (args) => (args.length === 3 ? (/env\(/.test(args[1]) ? args[0] : args[1]) : null);

function hexRgb(h) {
  h = h.replace("#", "");
  if (h.length === 3 || h.length === 4) h = [...h.slice(0, 3)].map((c) => c + c).join("");
  if (h.length !== 6 && h.length !== 8) return null;
  return [0, 2, 4].map((k) => parseInt(h.slice(k, k + 2), 16)).join(",");
}

// "var(--a, var(--b, #fff))" -> "var(--a-rgb, var(--b-rgb, 255,255,255))"
function rgbRef(c, vars) {
  c = c.trim();
  const m = /^var\((--[\w-]+)\s*(?:,\s*(.+))?\)$/.exec(c);
  if (m) {
    vars.add(m[1].slice(2));
    const fb = m[2] ? rgbRef(m[2], vars) : null;
    return fb ? `var(${m[1]}-rgb, ${fb})` : `var(${m[1]}-rgb)`;
  }
  if (/^#[0-9a-f]+$/i.test(c)) return hexRgb(c);
  const rgb = /^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)/.exec(c);
  if (rgb) return `${rgb[1]},${rgb[2]},${rgb[3]}`;
  if (c === "white") return "255,255,255";
  if (c === "black") return "0,0,0";
  return null;
}

// color-mix(in srgb, X p%, Y): X at p% over Y. Y transparent is exact; any other Y
// is approximated as X at p% (drawn over whatever is behind it).
function colorMix(args, vars) {
  if (args.length !== 3 || !/^in srgb$/i.test(args[0])) return null;
  const m = /^(.*\S)\s+([\d.]+)%$/.exec(args[1]);
  let color, pct;
  if (m) { color = m[1]; pct = +m[2]; }
  else {
    const m2 = /^(.*\S)\s+([\d.]+)%$/.exec(args[2]);
    if (!m2) return null;
    color = m2[1]; pct = 100 - +m2[2];
  }
  const ref = rgbRef(color, vars);
  return ref ? `rgba(${ref}, ${+(pct / 100).toFixed(3)})` : null;
}

// ---------------------------------------------------------------- the transform
export function compatCss(source) {
  const root = postcss.parse(source);
  const mixVars = new Set();
  const arSelectors = new Set();
  const flexInfo = new Map(); // selector -> { flex, column, wrap }

  // :where(.svelte-x) -> .svelte-x
  root.walkRules((r) => {
    if (r.selector.includes(":where(")) r.selector = r.selector.replace(/:where\((\.svelte-[\w-]+)\)/g, "$1");
  });

  // Which selectors are flex containers, and in which direction (across all rules).
  root.walkDecls((d) => {
    const sel = d.parent.selector;
    if (!sel) return;
    const info = flexInfo.get(sel) || {};
    if (d.prop === "display" && /\bflex\b|inline-flex/.test(d.value)) info.flex = true;
    if (d.prop === "flex-direction" || d.prop === "flex-flow") info.column = /column/.test(d.value) || info.column;
    if ((d.prop === "flex-wrap" || d.prop === "flex-flow") && /\bwrap\b/.test(d.value)) info.wrap = true;
    flexInfo.set(sel, info);
  });

  root.walkDecls((d) => {
    let v = d.value;
    const orig = v;
    if (/color-mix\(/.test(v)) v = mapCalls(v, "color-mix", (a) => colorMix(a, mixVars));
    if (/(^|[^\w-])(min|max|clamp)\(/.test(v)) {
      v = mapCalls(v, "clamp", pickClamp);
      v = mapCalls(v, "min", pick);
      v = mapCalls(v, "max", pick);
    }
    if (v !== orig && !/color-mix\(|(^|[^\w-])(min|max|clamp)\(/.test(v)) {
      d.cloneBefore({ value: v }); // fallback first; the original wins where understood
    }
    if (d.prop === "aspect-ratio" && d.parent.selector) {
      d.cloneBefore({ prop: "--rc-ar", value: d.value });
      d.parent.selector.split(",").forEach((s) => arSelectors.add(s.trim()));
    }
  });

  // flex gap -> margins, only when html.rc-nofgap (set by compat.js after a test)
  root.walkRules((r) => {
    if (r.parent.type === "atrule" && /keyframes/.test(r.parent.name)) return;
    let col = null, row = null;
    r.walkDecls((d) => {
      if (d.prop === "gap" || d.prop === "grid-gap") {
        const p = d.value.trim().split(/\s+/);
        row = p[0]; col = p[1] || p[0];
      }
      if (d.prop === "column-gap") col = d.value;
      if (d.prop === "row-gap") row = d.value;
    });
    if (col == null && row == null) return;
    const info = flexInfo.get(r.selector);
    if (!info?.flex) return;
    const sels = r.selector.split(",").map((s) => s.trim());
    const pre = (suffix) => sels.map((s) => `html.rc-nofgap ${s}${suffix}`).join(", ");
    const add = [];
    if (info.wrap) {
      if (col && col !== "0") add.push(postcss.rule({ selector: pre(" > *"), nodes: [postcss.decl({ prop: "margin-right", value: col })] }));
      if (row && row !== "0") add.push(postcss.rule({ selector: pre(" > *"), nodes: [postcss.decl({ prop: "margin-bottom", value: row })] }));
    } else if (info.column) {
      if (row && row !== "0") add.push(postcss.rule({ selector: pre(" > :not(:last-child)"), nodes: [postcss.decl({ prop: "margin-bottom", value: row })] }));
    } else if (col && col !== "0") {
      add.push(postcss.rule({ selector: pre(" > :not(:last-child)"), nodes: [postcss.decl({ prop: "margin-right", value: col })] }));
    }
    let after = r;
    for (const n of add) { after.after(n); after = n; }
  });

  // @container (max-width: X) -> @media (max-width: X + 250px)
  root.walkAtRules("container", (a) => {
    const m = /\(\s*max-width:\s*([\d.]+)px\s*\)/.exec(a.params);
    if (!m) { a.remove(); return; }
    a.name = "media";
    a.params = `(max-width: ${+m[1] + 250}px)`;
  });

  // Tell compat.js which variables need an -rgb twin and which elements need a height.
  const meta = [];
  if (mixVars.size) meta.push(postcss.decl({ prop: "--rc-mix", value: `"${[...mixVars].join(" ")}"` }));
  if (arSelectors.size) meta.push(postcss.decl({ prop: "--rc-ar-sel", value: `"${[...arSelectors].join("|").replace(/"/g, "'")}"` }));
  // Every sheet carries its own copy; compat.js reads them from each sheet's rules.
  if (meta.length) root.append(postcss.rule({ selector: "html", nodes: meta }));
  return root.toString();
}
