// Controller families (and a few models with their own shape) and their button names/icons.
//
// Browsers report every pad in the "standard" layout, which is positional:
// button 0 is always the bottom face button, 1 the right one, 2 the left, 3 the top.
// Only the printed names differ between families.
// The M30 has six face buttons: its Z and C sit on the trigger numbers (lt, rt),
// see padfix.js. "round" lists buttons that are face buttons besides the usual four.

export const STYLES = {
  xbox: {
    name: "Xbox",
    face: { south: "A", east: "B", west: "X", north: "Y" },
    color: { south: "#3fbf5f", east: "#e0453a", west: "#3a7de0", north: "#e0b53a" },
    lb: "LB", rb: "RB", lt: "LT", rt: "RT", l3: "LS", r3: "RS", start: "Menu", select: "View", home: "Guide",
  },
  ps: {
    name: "PlayStation",
    face: { south: "✕", east: "○", west: "□", north: "△" },
    color: { south: "#7fa8ff", east: "#ff6b6b", west: "#f48fd8", north: "#47d6a8" },
    lb: "L1", rb: "R1", lt: "L2", rt: "R2", l3: "L3", r3: "R3", start: "Options", select: "Share", home: "PS",
  },
  nintendo: {
    name: "Nintendo",
    face: { south: "B", east: "A", west: "Y", north: "X" },
    color: { south: "#cfd3e6", east: "#cfd3e6", west: "#cfd3e6", north: "#cfd3e6" },
    lb: "L", rb: "R", lt: "ZL", rt: "ZR", l3: "LS", r3: "RS", start: "+", select: "−", home: "Home",
  },
  sn30pro: {
    name: "8BitDo SN30 Pro",
    face: { south: "B", east: "A", west: "Y", north: "X" },
    color: { south: "#cfd3e6", east: "#cfd3e6", west: "#cfd3e6", north: "#cfd3e6" },
    lb: "L", rb: "R", lt: "L2", rt: "R2", l3: "LS", r3: "RS", start: "Start", select: "Select", home: "Home",
  },
  m30: {
    name: "8BitDo M30",
    face: { south: "A", east: "B", west: "X", north: "Y" },
    color: { south: "#cfd3e6", east: "#cfd3e6", west: "#cfd3e6", north: "#cfd3e6", lt: "#cfd3e6", rt: "#cfd3e6" },
    round: ["lt", "rt"],
    lb: "L", rb: "R", lt: "Z", rt: "C", l3: "LS", r3: "RS", start: "Start", select: "−", home: "Home",
  },
};

// 8BitDo pads copy an Xbox pad's USB ids (045e:02e0) in X-input mode, but keep
// their own Bluetooth name, which browsers put in the pad's id. Browsers that
// only say "Xbox 360 Controller (XInput)" (Windows) can't tell them apart.
const SN30PRO_ID = /8bitdo.*s[fn]30 ?pro(?! ?(\+|plus|2))/i;
/** An M30 in X-input mode: the only mode whose button order padfix.js knows. */
export const isM30 = (id) => /8bitdo.*m30/i.test(id || "") && /045e.*02e0/i.test(id || "");

export function styleOf(pad) {
  const id = (pad?.id || "").toLowerCase();
  if (isM30(id)) return "m30";
  if (SN30PRO_ID.test(id)) return "sn30pro";
  if (/054c|playstation|dualsense|dualshock|ps[345]|wireless controller \(std/.test(id)) return "ps";
  if (/057e|nintendo|pro controller|joy-con|switch/.test(id)) return "nintendo";
  return "xbox";
}

/** Menu buttons: which ones confirm, and which goes back. The bottom button
 *  confirms and the right one goes back, except on Switch controllers and the SN30
 *  Pro, where A (right) confirms and B (bottom) goes back as on a Nintendo console. On the M30, C
 *  confirms as well as A. Menus only: games get the buttons as they are. */
const MENU = {
  nintendo: { ok: ["east"], back: "south" },
  sn30pro: { ok: ["east"], back: "south" },
  m30: { ok: ["south", "rt"], back: "east" },
};
export const menuKeys = (style) => MENU[style] || { ok: ["south"], back: "east" };
const BTN_INDEX = { south: 0, east: 1, lt: 6, rt: 7 };
const isDown = (pad, btn) => { const b = pad.buttons[BTN_INDEX[btn]]; return !!b && (b.pressed || b.value > 0.5); };
export const okHeld = (pad) => menuKeys(styleOf(pad)).ok.some((b) => isDown(pad, b));
export const backHeld = (pad) => isDown(pad, menuKeys(styleOf(pad)).back);

/** Style of the pad in player slot p, or `fallback` while no pad is there. */
export function styleForPlayer(p, fallback = "xbox") {
  const pad = Array.from(navigator.getGamepads?.() || []).filter(Boolean)[p];
  return pad ? styleOf(pad) : fallback;
}

/** Human name for an EmulatorJS gamepad label in the given style. */
export function padLabel(label, style = "xbox") {
  const s = STYLES[style] || STYLES.xbox;
  const map = {
    BUTTON_1: s.face.south, BUTTON_2: s.face.east, BUTTON_3: s.face.west, BUTTON_4: s.face.north,
    LEFT_TOP_SHOULDER: s.lb, RIGHT_TOP_SHOULDER: s.rb, LEFT_BOTTOM_SHOULDER: s.lt, RIGHT_BOTTOM_SHOULDER: s.rt,
    SELECT: s.select, START: s.start, LEFT_STICK: s.l3, RIGHT_STICK: s.r3,
    DPAD_UP: "D-Pad ↑", DPAD_DOWN: "D-Pad ↓", DPAD_LEFT: "D-Pad ←", DPAD_RIGHT: "D-Pad →",
    "LEFT_STICK_X:+1": "Left stick →", "LEFT_STICK_X:-1": "Left stick ←", "LEFT_STICK_Y:+1": "Left stick ↓", "LEFT_STICK_Y:-1": "Left stick ↑",
    "RIGHT_STICK_X:+1": "Right stick →", "RIGHT_STICK_X:-1": "Right stick ←", "RIGHT_STICK_Y:+1": "Right stick ↓", "RIGHT_STICK_Y:-1": "Right stick ↑",
  };
  if (map[label]) return map[label];
  if (!label) return "—";
  let m = label.match(/^GAMEPAD_(\d+)$/);
  if (m) return `Button ${m[1]}`;
  m = label.match(/^EXTRA_STICK_(\d+):([+-])1$/);
  if (m) return `Axis ${m[1]} ${m[2] === "+" ? "+" : "−"}`;
  return label;
}

/** Badge info for a logical button: south/east/west/north/lb/rb/lt/rt/start/select/home. */
export function glyph(btn, style = "xbox") {
  const s = STYLES[style] || STYLES.xbox;
  if (s.face[btn]) return { text: s.face[btn], color: s.color[btn], round: true };
  if (s.round?.includes(btn)) return { text: s[btn], color: s.color[btn], round: true };
  return { text: s[btn] || btn, color: null, round: false };
}

const LABEL_BTN = {
  BUTTON_1: "south", BUTTON_2: "east", BUTTON_3: "west", BUTTON_4: "north",
  LEFT_TOP_SHOULDER: "lb", RIGHT_TOP_SHOULDER: "rb", LEFT_BOTTOM_SHOULDER: "lt", RIGHT_BOTTOM_SHOULDER: "rt",
  SELECT: "select", START: "start", LEFT_STICK: "l3", RIGHT_STICK: "r3",
};
/** Logical button for an EmulatorJS label (null for d-pad/sticks). */
export function labelButton(label) {
  return LABEL_BTN[label] || null;
}

/** Fast-forward / rewind hotkey names in the connected controller's terms. */
export function ffKeyName(id, style = "xbox", busy = null, combo = []) {
  const s = STYLES[style] || STYLES.xbox;
  // no triggers on the M30: see hotkeyOn in prefs.js
  if (style === "m30" && (id === "lt" || id === "rt")) {
    const b = id === "lt" ? s.lb : s.rb, combo = `${s.select} + ${b}`;
    const here = busy === null ? `${b}, or ${combo} in games that use ${b}` : busy ? combo : b;
    return `${here} (${id.toUpperCase()} on other controllers)`;
  }
  if (combo.includes(id)) return `${s.select} + ${s[id]} (${s[id]} on other systems)`;
  return {
    none: "No button",
    "select+rb": `${s.select} + ${s.rb}`,
    "select+rt": `${s.select} + ${s.rt}`,
    "select+lb": `${s.select} + ${s.lb}`,
    "select+lt": `${s.select} + ${s.lt}`,
    rt: s.rt, lt: s.lt, rb: s.rb, lb: s.lb,
    r3: `Right stick click (${s.r3})`,
    l3: `Left stick click (${s.l3})`,
  }[id] || id;
}
