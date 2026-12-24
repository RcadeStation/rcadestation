import { firm } from "./prefs.js";
import { styleOf, okHeld, backHeld } from "./padstyle.js";
import { hatBase } from "./padfix.js";
// Controller navigation for the whole interface.
//
// D-pad / left stick move focus spatially between focusable elements,
// A activates, B goes back, LB/RB switch systems, Y toggles favorite,
// X opens search. Fires window events so views can react:
//   rcade:back, rcade:tab {detail: -1|1}, rcade:y, rcade:x, rcade:start
//
// Navigation is suspended while `isSuspended()` returns true (a game is running:
// the player handles its own input).

const SELECTOR = 'button:not([disabled]), a[href], input:not([disabled]):not([type="hidden"]), select, textarea, [tabindex="0"], [data-nav]';
const REPEAT_DELAY = 380, REPEAT_RATE = 85, DEAD = 0.5;
const seenPads = new Set();   // pad indexes seen so far
const stuck = new Set();      // inputs held since their pad appeared

let suspended = () => false;
let paused = false;
/** Temporarily stop UI navigation (e.g. while capturing a button for remapping). */
export function setNavPaused(v) { paused = v; }
/** A remap is listening for a button (RemapGrid): presses aren't for the menu now. */
export function isNavPaused() { return paused; }
let onCount = () => {};
let onStyle = () => {};
let lastStyle = null;
let raf = 0;
const held = {}; // key -> {since, last}

export function startGamepadNav({ isSuspended, onConnectedCount, onPadStyle } = {}) {
  if (isSuspended) suspended = isSuspended;
  if (onPadStyle) onStyle = onPadStyle;
  if (onConnectedCount) onCount = onConnectedCount;
  window.addEventListener("gamepadconnected", () => { countPads(); wake(); });
  window.addEventListener("gamepaddisconnected", countPads);
  window.addEventListener("mousemove", () => document.body.classList.remove("pad-mode"), { passive: true });
  window.addEventListener("keydown", (e) => {
    if (e.key.startsWith("Arrow") || e.key === "Tab") document.body.classList.add("pad-mode");
  });
  // remember the last page control used (not ones in dialogs), see keepPlace()
  document.addEventListener("focusin", (e) => { if (!e.target.closest?.("[data-nav-scope], iframe")) lastEl = e.target; });
  countPads();
  wake();
}

// The loop runs only while a controller is connected: a page polling every
// frame for nothing makes the browser draw every frame too, which on a phone
// or tablet costs battery and the game's CPU time.
function wake() {
  if (!raf) loop();
}

// ------------------------------------------------------------ keeping your place
// Closing a dialog or a game removes whatever had focus, and reloading a list
// can drop it too. Without this the next D-pad press would start over at the
// first control on the page (Home in the top bar).
let lastEl = null;
let placeTimer = 0;

function usable(el, root = document.body) {
  return !!el && el.isConnected && el !== document.body && root.contains(el) && visible(el);
}

/** Where to go back to: the control last used, or the card of game `id` when
 *  that control is gone or belongs to another game. */
function placeFor(id) {
  const ok = usable(lastEl);
  const its = ok ? lastEl.closest("[data-game-id]")?.dataset.gameId : null;
  if (ok && (!id || !its || Number(its) === id)) return lastEl;
  const card = id ? Array.from(document.querySelectorAll(`main [data-game-id="${id}"]`)).find(visible) : null;
  return card || (ok ? lastEl : null);
}

/** Put focus back on the page for the next `ms`, as often as it gets lost
 *  (the lists reload and reorder after a game). Stops as soon as the player
 *  moves on to something else. */
export function keepPlace(id = null, ms = 2500) {
  clearInterval(placeTimer);
  const until = performance.now() + ms;
  let placed = null, size = "";
  const tick = () => {
    const cur = document.activeElement;
    const lost = !cur || cur === document.body || cur.tagName === "IFRAME";
    if (performance.now() > until || (placed && !lost && cur !== placed)) return clearInterval(placeTimer);
    if (suspended() || document.querySelector("[data-nav-scope]")) return;
    if (lost) {
      const el = placeFor(id);
      if (el) { el.focus({ preventScroll: true }); placed = el; }
      else if (until - performance.now() < ms - 600) autoFocus(document.querySelector("main"));   // nothing to go back to
    }
    // leaving full screen changes the layout: bring it back if it's mostly
    // hidden, but otherwise leave the scrolling alone (the player may be using the wheel)
    const now = `${innerWidth}x${innerHeight}`;
    if (placed && document.activeElement === placed && now !== size) {
      size = now;
      const r = placed.getBoundingClientRect(), mid = r.top + r.height / 2;
      if (mid < 0 || mid > innerHeight) placed.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  };
  placeTimer = setInterval(tick, 80);
}

function countPads() {
  const list = Array.from(navigator.getGamepads?.() || []).filter(Boolean);
  onCount(list.length);
  if (list.length && !lastStyle) setStyle(styleOf(list[0]));
}

function setStyle(st) {
  if (st !== lastStyle) {
    lastStyle = st;
    onStyle(st);
  }
}

function pads() {
  return Array.from(navigator.getGamepads?.() || []).filter((p) => p && p.connected);
}

function loop() {
  const list = pads();
  if (!list.length) {
    raf = 0;
    for (const k in held) delete held[k];
    return;
  }
  raf = requestAnimationFrame(loop);
  // icons follow whichever controller was used last
  for (const p of list) if (p.buttons.some((b) => b.pressed)) { setStyle(styleOf(p)); break; }
  if (paused || suspended() || !document.hasFocus()) {
    for (const k in held) delete held[k];
    return;
  }
  const now = performance.now();
  const state = {};
  for (const p of list) {
    const b = (i) => p.buttons[i]?.pressed;
    const ax = p.axes[0] || 0, ay = p.axes[1] || 0;
    if (p.mapping === "standard") {
      state.up ||= b(12) || ay < -DEAD;
      state.down ||= b(13) || ay > DEAD;
      state.left ||= b(14) || ax < -DEAD;
      state.right ||= b(15) || ax > DEAD;
    } else {
      // raw layout: D-pad as a hat (virtual buttons) or as axes 6/7
      const h = hatBase(p);
      const dx = p.axes.length > 6 && Math.abs(p.axes[6]) <= 1 ? p.axes[6] : 0;
      const dy = p.axes.length > 7 && Math.abs(p.axes[7]) <= 1 ? p.axes[7] : 0;
      state.up ||= (h >= 0 && b(h)) || dy < -DEAD || ay < -DEAD;
      state.down ||= (h >= 0 && b(h + 1)) || dy > DEAD || ay > DEAD;
      state.left ||= (h >= 0 && b(h + 2)) || dx < -DEAD || ax < -DEAD;
      state.right ||= (h >= 0 && b(h + 3)) || dx > DEAD || ax > DEAD;
    }
    state.a ||= okHeld(p);
    state.b ||= backHeld(p);
    state.x ||= b(2);
    state.y ||= b(3);
    state.lb ||= b(4);
    state.rb ||= b(5);
    // triggers: a button on most pads, an analog value on some
    const lt = firm(p.buttons[6]), rt = firm(p.buttons[7]);
    if (styleOf(p) === "m30") {
      // no triggers on this pad, these are its Z and C: C confirms (see
      // menuKeys), and Z takes the right trigger's job
      state.rt ||= lt;
    } else {
      state.lt ||= lt;
      state.rt ||= rt;
    }
    state.start ||= b(9);
  }
  // opposite directions together (a drifting or misread axis) cancel out
  if (state.up && state.down) state.up = state.down = false;
  if (state.left && state.right) state.left = state.right = false;
  // anything already held when a pad first shows up is ignored until it's
  // released (a stuck axis or a trigger resting "pressed" can't take over)
  const fresh = list.some((p) => !seenPads.has(p.index));
  for (const p of list) seenPads.add(p.index);
  if (fresh) for (const k of Object.keys(state)) if (state[k]) stuck.add(k);
  for (const k of [...stuck]) if (!state[k]) stuck.delete(k);
  for (const k of stuck) state[k] = false;
  for (const key of Object.keys(state)) {
    const on = state[key];
    if (!on) {
      delete held[key];
      continue;
    }
    const h = held[key];
    const repeatable = ["up", "down", "left", "right", "lt", "rt"].includes(key);
    if (!h) {
      held[key] = { since: now, last: now };
      press(key);
    } else if (repeatable && now - h.since > REPEAT_DELAY && now - h.last > REPEAT_RATE) {
      h.last = now;
      press(key, true);
    }
  }
}

// ------------------------------------------------------------ dropdown picker
// A on a <select> opens this list instead of cycling values: D-pad to move,
// A to pick, B to cancel.
let picker = null;

function openPicker(sel) {
  closePicker();
  const r = sel.getBoundingClientRect();
  const wrap = document.createElement("div");
  wrap.className = "pad-picker";
  const list = document.createElement("div");
  list.className = "pad-picker-list";
  list.setAttribute("role", "listbox");
  Array.from(sel.options).forEach((o, i) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "pad-picker-opt" + (i === sel.selectedIndex ? " on" : "");
    b.textContent = o.textContent;
    b.disabled = o.disabled;
    b.onclick = () => choose(i);
    list.appendChild(b);
  });
  wrap.appendChild(list);
  wrap.onclick = (e) => { if (e.target === wrap) closePicker(); };
  document.body.appendChild(wrap);
  // place it over the select, kept on screen
  const h = Math.min(list.scrollHeight, window.innerHeight * 0.6);
  let top = r.top;
  if (top + h > window.innerHeight - 12) top = Math.max(12, window.innerHeight - 12 - h);
  list.style.top = `${top}px`;
  list.style.left = `${Math.min(r.left, window.innerWidth - Math.max(r.width, 220) - 12)}px`;
  list.style.minWidth = `${Math.max(r.width, 220)}px`;
  picker = { sel, list, index: Math.max(0, sel.selectedIndex) };
  highlight();

  function choose(i) {
    sel.selectedIndex = i;
    sel.dispatchEvent(new Event("input", { bubbles: true }));
    sel.dispatchEvent(new Event("change", { bubbles: true }));
    closePicker();
  }
  picker.choose = choose;
}

function highlight() {
  const opts = picker.list.children;
  Array.from(opts).forEach((o, i) => o.classList.toggle("hl", i === picker.index));
  opts[picker.index]?.scrollIntoView({ block: "nearest" });
}

function closePicker() {
  if (!picker) return;
  const sel = picker.sel;
  picker.list.parentElement.remove();
  picker = null;
  sel.focus({ preventScroll: true });
}

function pickerPress(key) {
  const n = picker.list.children.length;
  if (key === "up") picker.index = (picker.index - 1 + n) % n;
  else if (key === "down") picker.index = (picker.index + 1) % n;
  else if (key === "a") return picker.choose(picker.index);
  else if (key === "b") return closePicker();
  else return;
  highlight();
}

export function isPickerOpen() { return !!picker; }

// A full-screen interface (the TV-mode crossbar) can take controller presses:
// the handler returns true when it used the press, false to let normal
// focus navigation have it.
let padOverride = null;
export function setPadOverride(fn) { padOverride = fn; }

/** A press from outside the browser's controller reading (the desktop app's Guide menu gets
 *  the controller from the app): moves and selects as a controller here would. */
export function navPress(key) {
  if (paused) return;
  press(key);
}

function press(key, repeat = false) {
  document.body.classList.add("pad-mode");
  if (picker) return pickerPress(key);
  if (padOverride && padOverride(key)) return;
  switch (key) {
    case "up": case "down": case "left": case "right":
      return move(key, repeat);
    case "a": {
      const el = document.activeElement;
      if (el && el !== document.body) {
        if (el.tagName === "SELECT") openPicker(el);
        else el.click();
      } else resume(scope());
      return;
    }
    case "b": return fire("rcade:back");
    case "x": return fire("rcade:x");
    case "y": return fire("rcade:y");
    case "lb": return fire("rcade:tab", -1);
    case "rb": return fire("rcade:tab", 1);
    case "lt": return fire("rcade:trigger", -1);
    case "rt": return fire("rcade:trigger", 1);
    case "start": return fire("rcade:start");
  }
}

function fire(name, detail) {
  window.dispatchEvent(new CustomEvent(name, { detail }));
}

function cycleSelect(sel, dir) {
  const n = sel.options.length;
  sel.selectedIndex = (sel.selectedIndex + dir + n) % n;
  sel.dispatchEvent(new Event("change", { bubbles: true }));
  sel.dispatchEvent(new Event("input", { bubbles: true }));
}

function scope() {
  const scopes = document.querySelectorAll("[data-nav-scope]");
  return scopes.length ? scopes[scopes.length - 1] : document.body;
}

function visible(el) {
  if (el.getAttribute("tabindex") === "-1") return false;
  const r = el.getBoundingClientRect();
  if (r.width === 0 || r.height === 0) return false;
  if (el.closest("[inert], [data-nav-skip]")) return false;
  const st = getComputedStyle(el);
  return st.visibility !== "hidden" && st.display !== "none";
}

/** Focus the first control, but only when a controller or keyboard is driving
 *  the UI (mouse users shouldn't see a focus ring jump around). */
export function autoFocus(root) {
  const pads = Array.from(navigator.getGamepads?.() || []).some(Boolean);
  if (pads || document.body.classList.contains("pad-mode")) focusFirst(root || scope());
}

export function focusFirst(root = scope()) {
  if (!root) return;                 // the menu closed in the meantime
  const pref = root.querySelector("[data-autofocus]");
  const el = pref && visible(pref) ? pref : Array.from(root.querySelectorAll(SELECTOR)).find(visible);
  if (el) focusEl(el);
}

/** Nothing is focused: carry on from the last control used, else the first one. */
function resume(root) {
  if (usable(lastEl, root)) focusEl(lastEl);
  else focusFirst(root);
}

function focusEl(el) {
  el.focus({ preventScroll: true });
  el.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
  // keep a bit of the row above visible when moving up through grids
}

/** The column an element belongs to, for up/down navigation. */
function zoneOf(el) {
  return el.closest("[data-nav-zone], .topnav, .shell > aside, .shell > main, .userscol") || null;
}

function move(dir, repeat = false) {
  const root = scope();
  const cur = document.activeElement;
  if (!cur || cur === document.body || !root.contains(cur)) return resume(root);

  // Selects: left/right move on like anywhere else (A opens the list). Only in the in-game
  // menu ([data-nav-cycle], one column of settings) do they change the value in place.
  if (cur.tagName === "SELECT" && (dir === "left" || dir === "right") && cur.closest("[data-nav-cycle]")) return cycleSelect(cur, dir === "left" ? -1 : 1);
  // sliders: left/right change the value
  if (cur.type === "range" && (dir === "left" || dir === "right")) {
    const step = Number(cur.step) || 1;
    cur.value = Number(cur.value) + (dir === "left" ? -step : step);
    cur.dispatchEvent(new Event("input", { bubbles: true }));
    return;
  }

  const a = cur.getBoundingClientRect();
  const ax = a.left + a.width / 2, ay = a.top + a.height / 2;
  // Up/down stay inside the column you're in (system list, page, player list):
  // at the end of the system list, down does nothing instead of jumping to a
  // game. Left/right move between columns.
  const vertical = dir === "up" || dir === "down";
  const zone = vertical ? zoneOf(cur) : null;
  let best = null, bestScore = Infinity;
  for (const el of root.querySelectorAll(SELECTOR)) {
    if (el === cur || !visible(el)) continue;
    if (zone && zoneOf(el) !== zone) continue;
    const b = el.getBoundingClientRect();
    const bx = b.left + b.width / 2, by = b.top + b.height / 2;
    let primary, secondary;
    if (dir === "right") { primary = b.left - a.right + 1; secondary = Math.abs(by - ay); if (bx <= ax) continue; }
    if (dir === "left") { primary = a.left - b.right + 1; secondary = Math.abs(by - ay); if (bx >= ax) continue; }
    if (dir === "down") { primary = b.top - a.bottom + 1; secondary = Math.abs(bx - ax); if (by <= ay) continue; }
    if (dir === "up") { primary = a.top - b.bottom + 1; secondary = Math.abs(bx - ax); if (by >= ay) continue; }
    primary = Math.max(primary, 0);
    // overlap on the cross axis is strongly preferred (stay in the same row/column)
    const overlap = dir === "left" || dir === "right"
      ? Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)
      : Math.min(a.right, b.right) - Math.max(a.left, b.left);
    const score = primary + secondary * (overlap > 0 ? 0.3 : 2.5);
    if (score < bestScore) { bestScore = score; best = el; }
  }
  // nothing further up in this column: the top bar; nothing below the top bar: the page
  if (!best && vertical && zone) {
    const target = dir === "up" && !zone.classList.contains("topnav") ? document.querySelector(".topnav")
      : dir === "down" && zone.classList.contains("topnav") ? document.querySelector(".shell > main") : null;
    if (target) {
      let bd = Infinity;
      for (const el of target.querySelectorAll(SELECTOR)) {
        if (!visible(el)) continue;
        const b = el.getBoundingClientRect();
        const d = Math.abs((b.left + b.width / 2) - ax) + (dir === "down" ? Math.max(0, b.top) : 0);
        if (d < bd) { bd = d; best = el; }
      }
    }
  }
  // past the top or bottom of a menu, dialog or the player list: wrap around
  // (up from the first item reaches the last, e.g. "Exit game"). Only on a
  // fresh press: holding the d-pad stops at the end instead of looping. Never
  // in the main page (it would jump through the whole library) or the system
  // list (scrolling down it should stop at the last system).
  if (!best && vertical && !repeat
      && (root !== document.body || (zone && !zone.matches(".shell > main, .topnav, .shell > aside")))) {
    best = wrapTarget(root, zone, dir, a);
  }
  if (best) focusEl(best);
  else fire("rcade:edge", dir);
}

/** The control at the other end of the current column: the lowest when going
 *  up past the top, the highest when going down past the bottom. Prefers
 *  controls in line with the current one. */
function wrapTarget(root, zone, dir, a) {
  let best = null, bestKey = null;
  for (const el of root.querySelectorAll(SELECTOR)) {
    if (el === document.activeElement || !visible(el)) continue;
    if (zone && zoneOf(el) !== zone) continue;
    const b = el.getBoundingClientRect();
    const inLine = Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0;
    const edge = dir === "up" ? -b.bottom : b.top;           // smaller is further
    const key = [inLine ? 0 : 1, edge, Math.abs(b.left - a.left)];
    if (!bestKey || key[0] < bestKey[0] || (key[0] === bestKey[0] && (key[1] < bestKey[1] - 1 || (Math.abs(key[1] - bestKey[1]) <= 1 && key[2] < bestKey[2])))) {
      best = el; bestKey = key;
    }
  }
  return best;
}
