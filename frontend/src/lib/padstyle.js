// Controller families and their button names/icons.
//
// Browsers report every pad in the "standard" layout, which is positional:
// button 0 is always the bottom face button, 1 the right one, 2 the left, 3 the top.
// Only the printed names differ between families.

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
};

export function styleOf(pad) {
  const id = (pad?.id || "").toLowerCase();
  if (/054c|playstation|dualsense|dualshock|ps[345]|wireless controller \(std/.test(id)) return "ps";
  if (/057e|nintendo|pro controller|joy-con|switch/.test(id)) return "nintendo";
  return "xbox";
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
export function ffKeyName(id, style = "xbox") {
  const s = STYLES[style] || STYLES.xbox;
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
