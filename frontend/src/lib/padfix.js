import { isM30 } from "./padstyle.js";
// Controller compatibility layer.
//
// Browsers only guarantee a fixed layout for pads they recognize ("standard"
// mapping). Others come through raw: the D-pad is often a single "hat" axis
// whose value encodes 8 directions, and sticks/triggers land on other axes.
// We wrap navigator.getGamepads() so a hat D-pad also appears as four extra
// buttons (up, down, left, right) that menus, remapping and the emulator can
// all use like normal buttons.

const HAT = [ // value the hat axis reports for each direction (Chrome/Firefox on Linux/Windows)
  [-1.0, ["up"]], [-0.714, ["up", "right"]], [-0.428, ["right"]], [-0.143, ["down", "right"]],
  [0.143, ["down"]], [0.428, ["down", "left"]], [0.714, ["left"]], [1.0, ["up", "left"]],
];
const DIRS = ["up", "down", "left", "right"];

function hatDirs(v) {
  if (v > 1.1 || v < -1.1) return [];           // neutral is ~1.286
  for (const [val, dirs] of HAT) if (Math.abs(v - val) < 0.08) return dirs;
  return [];
}

const hatAxis = new Map(); // pad index -> axis index used as a hat (once seen at rest)

function detectHat(p) {
  if (hatAxis.has(p.index)) return hatAxis.get(p.index);
  // a hat rests at ~1.286, which no stick or trigger ever reports
  const i = p.axes.findIndex((v) => v > 1.2 && v < 1.4);
  if (i >= 0) hatAxis.set(p.index, i);
  return i >= 0 ? i : -1;
}

/** Index of the first virtual hat button (up), or -1 if this pad has no hat. */
export function hatBase(p) {
  if (p && p.__hatBase !== undefined) return p.__hatBase; // already wrapped
  const h = p && p.mapping !== "standard" ? detectHat(p) : -1;
  return h >= 0 ? p.buttons.length : -1;
}

// ---- Xbox-style pads in their raw driver layout (Linux xpad/XInput order):
// A B X Y LB RB Back Start Guide LS RS, triggers on axes 2/5, D-pad on axes 6/7
// (or a hat). Face buttons and bumpers line up with the standard layout but
// Start/Select/Guide/triggers don't, which is why "Start does nothing".
const XBOX_ID = /xbox|x-box|xinput|045e|2dc8|8bitdo|0e6f|24c6|046d.*c21|gamesir|microsoft/i;

function looksXboxRaw(p) {
  return p.mapping !== "standard" && XBOX_ID.test(p.id || "") && p.buttons.length >= 11 && p.buttons.length <= 16 && p.axes.length >= 6;
}

// The first Bluetooth Xbox One S firmware (045e:02e0), which 8BitDo pads copy in
// X-input mode: ten buttons in a row, A B X Y LB RB View Menu LS RS, with the
// Guide/Home button sent as a keyboard key.
const OLD_BT_XBOX = /045e.*02e0/i;

// Xbox pads on Bluetooth (the kernel's HID driver, not xpad) report another
// raw order: right stick on axes 2/3, right trigger 4, left trigger 5, and 15-16
// buttons A B C X Y Z LB RB LT RT Back Start Guide LS RS (Share). Read with the
// USB order, the right stick came out as the triggers.
// Resting triggers (-1) tell the two apart: axis 2 on USB, axis 4 on Bluetooth.
// Without that, the Bluetooth pad's button count (15+, with 8 axes) decides;
// xpad pads with a D-pad as buttons also have 15 but only 6 axes.
function isBluetoothLayout(p, r0) {
  if ((r0[2] ?? 0) < -0.5) return false;
  if ((r0[4] ?? 0) < -0.5 && Math.abs(r0[2] ?? 0) < 0.3) return true;
  return p.buttons.length >= 15 && p.axes.length >= 8;
}

function btn(on, value = on ? 1 : 0) {
  return { pressed: !!on, touched: !!on, value };
}

// Each pad's axes as first seen at rest. Raw layouts differ: on some receivers
// axes 6/7 are a D-pad (rest 0), on others triggers (rest -1), and triggers
// rest at -1 on some drivers and 0 on others. Reading an axis against its own
// rest keeps a resting trigger from looking like "up held forever".
const rest = new Map(); // pad index -> axis values at rest
function restOf(p) {
  if (!rest.has(p.index)) rest.set(p.index, Array.from(p.axes || []));
  return rest.get(p.index);
}

function standardizeXbox(p) {
  const b = (i) => p.buttons[i]?.pressed;
  const ax = p.axes;
  const r0 = restOf(p);
  // a trigger: 0 at its rest value, 1 fully pressed (rest -1 -> range 2, rest 0 -> range 1)
  const trig = (i) => {
    const v = ax[i];
    if (v == null) return 0;
    const r = r0[i] ?? -1;
    return r < -0.5 ? Math.max(0, (v + 1) / 2) : Math.max(0, v);
  };
  const centered = (i) => ax.length > i && Math.abs(r0[i] ?? 0) < 0.3;
  const h = detectHat(p);
  const hat = h >= 0 ? hatDirs(ax[h]) : [];
  const dx = h < 0 && centered(6) ? ax[6] : 0, dy = h < 0 && centered(7) ? ax[7] : 0;
  if (isBluetoothLayout(p, r0)) {
    const lt = trig(5), rt = trig(4);
    const buttons = [
      btn(b(0)), btn(b(1)), btn(b(3)), btn(b(4)), btn(b(6)), btn(b(7)),
      btn(lt > 0.5, lt), btn(rt > 0.5, rt),
      btn(b(10)), btn(b(11)), btn(b(13)), btn(b(14)),
      btn(hat.includes("up") || dy < -0.5), btn(hat.includes("down") || dy > 0.5),
      btn(hat.includes("left") || dx < -0.5), btn(hat.includes("right") || dx > 0.5),
      btn(b(12)),
    ];
    return proxied(p, buttons, [ax[0] || 0, ax[1] || 0, ax[2] || 0, ax[3] || 0]);
  }
  const lt = trig(2), rt = trig(5);
  const buttons = [
    btn(b(0)), btn(b(1)), btn(b(2)), btn(b(3)), btn(b(4)), btn(b(5)),
    btn(lt > 0.5, lt), btn(rt > 0.5, rt),
    btn(b(6)), btn(b(7)), btn(b(9)), btn(b(10)),
    btn(hat.includes("up") || dy < -0.5), btn(hat.includes("down") || dy > 0.5),
    btn(hat.includes("left") || dx < -0.5), btn(hat.includes("right") || dx > 0.5),
    btn(b(8)),
  ];
  return proxied(p, buttons, [ax[0] || 0, ax[1] || 0, ax[3] || 0, ax[4] || 0]);
}

function proxied(p, buttons, axes) {
  return new Proxy(p, {
    get(t, k) {
      if (k === "buttons") return buttons;
      if (k === "axes") return axes;
      if (k === "mapping") return "standard";
      if (k === "__normalized") return true;
      const v = Reflect.get(t, k);
      return typeof v === "function" ? v.bind(t) : v;
    },
  });
}

// Firefox on Linux calls the Bluetooth Xbox pad "standard" but assumes the
// right stick is on RX/RY and the triggers on Z/RZ. On this pad Z/RZ are the
// right stick, so the stick comes out as LT/RT (a centered stick reads as LT half
// pressed), and the real triggers land on axes 6/7. Firefox only reports a value
// once it changes: until then a stick reads as centered and a trigger as released.
const IS_FIREFOX = typeof navigator !== "undefined" && /firefox/i.test(navigator.userAgent || "");
const ffSeen = new Map(); // pad index -> {b6, b7, a6low, a7low}
function looksFirefoxBtXbox(p) {
  return IS_FIREFOX && p.mapping === "standard" && p.axes.length === 8 && XBOX_ID.test(p.id || "");
}
function fixFirefoxBtXbox(p) {
  if (!ffSeen.has(p.index)) ffSeen.set(p.index, {});
  const seen = ffSeen.get(p.index);
  const v6 = p.buttons[6]?.value || 0, v7 = p.buttons[7]?.value || 0;
  if (v6) seen.b6 = true;
  if (v7) seen.b7 = true;
  const a6 = p.axes[6] || 0, a7 = p.axes[7] || 0;
  if (a6 < -0.5) seen.a6low = true;
  if (a7 < -0.5) seen.a7low = true;
  const stick = (v, ok) => (ok ? v * 2 - 1 : 0);
  const trig = (v, low) => (low ? Math.max(0, (v + 1) / 2) : Math.max(0, v));
  const lt = trig(a7, seen.a7low), rt = trig(a6, seen.a6low);
  const buttons = Array.from(p.buttons);
  buttons[6] = btn(lt > 0.5, lt);
  buttons[7] = btn(rt > 0.5, rt);
  const axes = [p.axes[0] || 0, p.axes[1] || 0, stick(v6, seen.b6), stick(v7, seen.b7)];
  return proxied(p, buttons, axes);
}

// Firefox on Linux also calls the old-firmware pad "standard", but reads its ten
// buttons in the newer firmware's order (A B C X Y Z LB RB ...): X and RB came
// out as extra buttons 18 and 19, Y as X, LB as Y, View and Menu as LB and RB.
// Home is button 17. (Measured on a real pad: Firefox gives a uinput copy of it
// Y and LB the other way round, so don't check this with a virtual one.) Firefox drops the two stick clicks; nothing here can bring them back.
const FF_LINUX = IS_FIREFOX && /linux/i.test(navigator.userAgent) && !/android/i.test(navigator.userAgent);
const FF_OLD_ORDER = [0, 1, 18, 2, 3, 19, 6, 7, 4, 5, -1, -1, 12, 13, 14, 15, 17];
function looksFirefoxOldXbox(p) {
  return FF_LINUX && p.mapping === "standard" && p.buttons.length === 20 && p.axes.length === 4 && OLD_BT_XBOX.test(p.id || "");
}

// The M30 sends L as LB, R as LT, Z as RB and C as RT. Put the shoulder buttons
// on LB/RB, where menus and games expect them, and Z/C on LT/RT.
const M30_ORDER = [0, 1, 2, 3, 4, 6, 5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16];

function reorder(p, order) {
  const src = p.buttons;
  return proxied(p, order.map((i) => src[i] || btn(false)), Array.from(p.axes));
}

function wrap(p) {
  const q = wrapLayout(p);
  return q && q.mapping === "standard" && isM30(q.id) ? reorder(q, M30_ORDER) : q;
}

function wrapLayout(p) {
  if (p && looksFirefoxOldXbox(p)) return reorder(p, FF_OLD_ORDER);
  if (p && looksFirefoxBtXbox(p)) return fixFirefoxBtXbox(p);
  if (!p || p.mapping === "standard") return p;
  if (looksXboxRaw(p)) return standardizeXbox(p);
  const h = detectHat(p);
  if (h < 0) return p;
  const dirs = hatDirs(p.axes[h]);
  const extra = DIRS.map((d) => {
    const on = dirs.includes(d);
    return { pressed: on, touched: on, value: on ? 1 : 0 };
  });
  return new Proxy(p, {
    get(t, k) {
      if (k === "buttons") return [...t.buttons, ...extra];
      if (k === "__hatBase") return t.buttons.length;
      const v = Reflect.get(t, k);
      return typeof v === "function" ? v.bind(t) : v;
    },
  });
}

// Input tools can create virtual mice that the browser lists as gamepads
// ("mouce-library-fake-mouse" on Linux). One sitting at index 0 would become
// player 1 in the emulator, and its moving axes would look like input, so
// they are hidden from everything.
function isNotPad(p) {
  return p.mapping !== "standard" && /mouse|mouce|keyboard|touchpad/i.test(p.id || "");
}

function renumber(p, i) {
  if (p.index === i) return p;
  return new Proxy(p, {
    get(t, k) {
      if (k === "index") return i;
      const v = Reflect.get(t, k);
      return typeof v === "function" ? v.bind(t) : v;
    },
  });
}

export function installPadFix() {
  if (!navigator.getGamepads || navigator.__rcadePadFix) return;
  const web = navigator.getGamepads.bind(navigator);
  // (the Linux app's own reading of the controllers, when it has one: desktop/ui/bridge.js)
  const app = () => { try { return (window.rcadeDesktop || window.parent?.rcadeDesktop)?.nativePads?.(); } catch { return null; } };
  const orig = () => app() || web();
  // Pads are renumbered 0, 1, 2… without gaps: EmulatorJS uses a pad's index
  // as its position in its own list, so a hidden device (or an empty slot
  // before the pad) would leave the pad's input going nowhere.
  navigator.getGamepads = () => Array.from(orig() || []).filter((p) => p && !isNotPad(p))
    .map((p, i) => renumber(wrap(p), i));
  navigator.__rcadePadFix = true;
}

const STICKS = ["LEFT_STICK_X", "LEFT_STICK_Y", "RIGHT_STICK_X", "RIGHT_STICK_Y"];
import { BUTTON_INDEX_LABEL } from "./prefs.js";

/** EmulatorJS label for a button / axis index. */
export function buttonLabel(i) {
  return i < 16 ? BUTTON_INDEX_LABEL[i] : `GAMEPAD_${i}`;
}
export function axisName(i) {
  return STICKS[i] || `EXTRA_STICK_${i}`;
}

/** Current value (0..1) of an EmulatorJS label on a pad. */
export function readLabel(p, label) {
  if (!p || !label) return 0;
  if (label.includes(":")) {
    const [name, dir] = label.split(":");
    const ai = STICKS.indexOf(name) >= 0 ? STICKS.indexOf(name) : Number(name.replace("EXTRA_STICK_", ""));
    const v = (p.axes[ai] || 0) * (dir === "+1" ? 1 : -1);
    return v > 0 ? Math.min(1, v) : 0;
  }
  const bi = BUTTON_INDEX_LABEL.indexOf(label) >= 0 ? BUTTON_INDEX_LABEL.indexOf(label) : Number(label.replace("GAMEPAD_", ""));
  // (a trigger's own depth: callers want more than halfway, see prefs.js firm)
  const b = p.buttons[bi];
  return b?.pressed ? (typeof b.value === "number" && b.value > 0 ? b.value : 1) : 0;
}
