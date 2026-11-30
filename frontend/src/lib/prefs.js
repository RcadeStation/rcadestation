// User preferences (stored server-side per account) and the controller model.

export const THEMES = [
  // colour
  { id: "sunset", name: "Chrome Sunset", group: "Colour", colors: ["#2b4bff", "#4a8cff", "#9a5cff"] },
  { id: "neon", name: "Neon Night", group: "Colour", colors: ["#8a00ff", "#ff2e97"] },
  { id: "vaporwave", name: "Vaporwave", group: "Colour", colors: ["#01cdfe", "#b967ff", "#ff71ce"] },
  { id: "outrun", name: "Outrun", group: "Colour", colors: ["#fd1d53", "#ff6c11", "#f9c80e"] },
  { id: "ocean", name: "Deep Ocean", group: "Colour", colors: ["#0d5bd7", "#1f8fff", "#3ee0d0"] },
  { id: "mint", name: "Mint Circuit", group: "Colour", colors: ["#19e3b1", "#3fa9ff"] },
  { id: "arcade", name: "Arcade Cabinet", group: "Colour", colors: ["#ff3b30", "#ff8a00", "#ffcc00"] },
  { id: "crimson", name: "Crimson", group: "Colour", colors: ["#8f0d22", "#e01e3c"] },
  { id: "royal", name: "Royal", group: "Colour", colors: ["#5b2bd9", "#7b4dff", "#f5c84c"] },
  { id: "sakura", name: "Sakura", group: "Colour", colors: ["#e0577f", "#ff8fab", "#ffc2d1"] },
  // neutral
  { id: "graphite", name: "Graphite", group: "Neutral", colors: ["#1d1f23", "#5d626c", "#c9ccd4"] },
  { id: "slate", name: "Slate", group: "Neutral", colors: ["#18222b", "#46607a", "#a7b7c6"] },
  { id: "espresso", name: "Espresso", group: "Neutral", colors: ["#231d18", "#8a6a4c", "#c9a27a"] },
  { id: "paper", name: "Paper (light)", group: "Neutral", colors: ["#f4f2ee", "#d9d5cc", "#2b2925"] },
  { id: "daylight", name: "Daylight (light)", group: "Neutral", colors: ["#f2f3fa", "#3d5afe", "#d6119c"] },
  // monochrome
  { id: "mono", name: "Pure Mono", group: "Monochrome", colors: ["#000000", "#7a7a7a", "#ffffff"] },
  { id: "amber", name: "Amber CRT", group: "Monochrome", colors: ["#0d0900", "#b87400", "#ffb000"] },
  { id: "phosphor", name: "Green Phosphor", group: "Monochrome", colors: ["#020a04", "#14833a", "#39ff7a"] },
  { id: "dmg", name: "Pocket (DMG)", group: "Monochrome", colors: ["#0f380f", "#306230", "#9bbc0f"] },
  { id: "vred", name: "Virtual Red", group: "Monochrome", colors: ["#0a0000", "#8a0000", "#ff1f1f"] },
];


// Shaders bundled with EmulatorJS (names must match its shader table).
export const SHADERS = [
  { id: "disabled", name: "None (sharp pixels)" },
  { id: "gameboy.glslp", name: "Game Boy dot matrix (Harlequin)", gb: true },
  { id: "gameboy-lcd.glslp", name: "Game Boy LCD (simple)", gb: true },
  { id: "crt-easymode.glslp", name: "CRT – Easymode" },
  { id: "crt-aperture.glslp", name: "CRT – Aperture grille" },
  { id: "crt-geom.glslp", name: "CRT – Curved (Geom)" },
  { id: "crt-mattias.glslp", name: "CRT – Mattias" },
  { id: "crt-lottes", name: "CRT – Lottes" },
  { id: "crt-zfast", name: "CRT – zFast (light)" },
  { id: "crt-beam", name: "CRT – Beam" },
  { id: "crt-caligari", name: "CRT – Caligari scanlines" },
  { id: "crt-yeetron", name: "CRT – Yeetron" },
  { id: "sabr", name: "Smooth – SABR" },
  { id: "2xScaleHQ.glslp", name: "Smooth – 2xScaleHQ" },
  { id: "4xScaleHQ.glslp", name: "Smooth – 4xScaleHQ" },
  { id: "bicubic", name: "Smooth – Bicubic" },
  { id: "mix-frames", name: "Mix frames (LCD ghosting)" },
];

export const ASPECTS = [
  { id: "core", name: "Original (core)" },
  { id: "4:3", name: "4:3" },
  { id: "16:9", name: "16:9" },
  { id: "full", name: "Stretch to screen" },
];

// RetroPad buttons in EmulatorJS/libretro index order.
export const RETRO_BUTTONS = [
  { i: 0, name: "B" }, { i: 8, name: "A" }, { i: 1, name: "Y" }, { i: 9, name: "X" },
  { i: 2, name: "Select" }, { i: 3, name: "Start" },
  { i: 4, name: "D-Pad Up" }, { i: 5, name: "D-Pad Down" }, { i: 6, name: "D-Pad Left" }, { i: 7, name: "D-Pad Right" },
  { i: 10, name: "L" }, { i: 11, name: "R" }, { i: 12, name: "L2" }, { i: 13, name: "R2" },
  { i: 14, name: "L3" }, { i: 15, name: "R3" },
  { i: 19, name: "Left Stick Up" }, { i: 18, name: "Left Stick Down" }, { i: 17, name: "Left Stick Left" }, { i: 16, name: "Left Stick Right" },
  { i: 23, name: "Right Stick Up" }, { i: 22, name: "Right Stick Down" }, { i: 21, name: "Right Stick Left" }, { i: 20, name: "Right Stick Right" },
];

// EmulatorJS gamepad labels (standard mapping order).
export const PAD_LABELS = {
  BUTTON_1: "A / Cross", BUTTON_2: "B / Circle", BUTTON_3: "X / Square", BUTTON_4: "Y / Triangle",
  LEFT_TOP_SHOULDER: "LB", RIGHT_TOP_SHOULDER: "RB", LEFT_BOTTOM_SHOULDER: "LT", RIGHT_BOTTOM_SHOULDER: "RT",
  SELECT: "View / Select", START: "Menu / Start", LEFT_STICK: "L3", RIGHT_STICK: "R3",
  DPAD_UP: "D-Pad ↑", DPAD_DOWN: "D-Pad ↓", DPAD_LEFT: "D-Pad ←", DPAD_RIGHT: "D-Pad →",
  "LEFT_STICK_X:+1": "LS →", "LEFT_STICK_X:-1": "LS ←", "LEFT_STICK_Y:+1": "LS ↓", "LEFT_STICK_Y:-1": "LS ↑",
  "RIGHT_STICK_X:+1": "RS →", "RIGHT_STICK_X:-1": "RS ←", "RIGHT_STICK_Y:+1": "RS ↓", "RIGHT_STICK_Y:-1": "RS ↑",
};
export const BUTTON_INDEX_LABEL = ["BUTTON_1", "BUTTON_2", "BUTTON_3", "BUTTON_4", "LEFT_TOP_SHOULDER", "RIGHT_TOP_SHOULDER",
  "LEFT_BOTTOM_SHOULDER", "RIGHT_BOTTOM_SHOULDER", "SELECT", "START", "LEFT_STICK", "RIGHT_STICK",
  "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT"];

const STICKS = {
  16: "LEFT_STICK_X:+1", 17: "LEFT_STICK_X:-1", 18: "LEFT_STICK_Y:+1", 19: "LEFT_STICK_Y:-1",
  20: "RIGHT_STICK_X:+1", 21: "RIGHT_STICK_X:-1", 22: "RIGHT_STICK_Y:+1", 23: "RIGHT_STICK_Y:-1",
};
const COMMON = {
  2: "SELECT", 3: "START", 4: "DPAD_UP", 5: "DPAD_DOWN", 6: "DPAD_LEFT", 7: "DPAD_RIGHT",
  10: "LEFT_TOP_SHOULDER", 11: "RIGHT_TOP_SHOULDER", 12: "LEFT_BOTTOM_SHOULDER", 13: "RIGHT_BOTTOM_SHOULDER",
  14: "LEFT_STICK", 15: "RIGHT_STICK", ...STICKS,
};
// Positional = RetroArch default: the bottom face button is RetroPad B.
export const LAYOUTS = {
  positional: { ...COMMON, 0: "BUTTON_1", 8: "BUTTON_2", 1: "BUTTON_3", 9: "BUTTON_4" },
  labels: { ...COMMON, 0: "BUTTON_2", 8: "BUTTON_1", 1: "BUTTON_4", 9: "BUTTON_3" },
};

export const KEYBOARD = {
  0: "x", 1: "s", 2: "v", 3: "enter", 4: "up arrow", 5: "down arrow", 6: "left arrow", 7: "right arrow",
  8: "z", 9: "a", 10: "q", 11: "e", 12: "tab", 13: "r", 16: "h", 17: "f", 18: "g", 19: "t",
  20: "l", 21: "j", 22: "k", 23: "i",
};

const DPAD = [{ i: 4, name: "D-Pad Up" }, { i: 5, name: "D-Pad Down" }, { i: 6, name: "D-Pad Left" }, { i: 7, name: "D-Pad Right" }];
const LSTICK = [{ i: 19, name: "Stick Up" }, { i: 18, name: "Stick Down" }, { i: 17, name: "Stick Left" }, { i: 16, name: "Stick Right" }];
const RSTICK = [{ i: 23, name: "Right Stick Up" }, { i: 22, name: "Right Stick Down" }, { i: 21, name: "Right Stick Left" }, { i: 20, name: "Right Stick Right" }];
const b = (i, name) => ({ i, name });

// The buttons each console actually has, named the way that console names them,
// mapped to the RetroPad slot the libretro core reads.
const SNES = [b(0, "B"), b(8, "A"), b(1, "Y"), b(9, "X"), b(10, "L"), b(11, "R"), b(2, "Select"), b(3, "Start"), ...DPAD];
const GENESIS = [b(1, "A"), b(0, "B"), b(8, "C"), b(10, "X"), b(9, "Y"), b(11, "Z"), b(3, "Start"), b(2, "Mode"), ...DPAD];
const PS1 = [b(0, "Cross ✕"), b(8, "Circle ○"), b(1, "Square □"), b(9, "Triangle △"), b(10, "L1"), b(11, "R1"), b(12, "L2"), b(13, "R2"),
  b(14, "L3"), b(15, "R3"), b(2, "Select"), b(3, "Start"), ...DPAD, ...LSTICK, ...RSTICK];
const PCE = [b(0, "II"), b(8, "I"), b(2, "Select"), b(3, "Run"), ...DPAD];
const SMS = [b(0, "1"), b(8, "2"), b(3, "Start / Pause"), ...DPAD];
const GB = [b(0, "B"), b(8, "A"), b(2, "Select"), b(3, "Start"), ...DPAD];
export const SYSTEM_BUTTONS = {
  nes: GB, fds: GB, gb: GB, gbc: GB,
  gba: [...GB.slice(0, 2), b(10, "L"), b(11, "R"), ...GB.slice(2)],
  snes: SNES, nds: [...SNES, b(12, "L2 (mic/lid)")], vb: [b(0, "B"), b(8, "A"), b(10, "L"), b(11, "R"), b(2, "Select"), b(3, "Start"), ...DPAD],
  md: GENESIS, segacd: GENESIS, "32x": GENESIS,
  sms: SMS, gg: SMS, sg1000: SMS,
  psx: PS1, psp: PS1.filter((x) => ![12, 13, 14, 15].includes(x.i) && x.i < 20),
  pce: PCE, tg16: PCE, pcecd: PCE, tgcd: PCE, sgx: PCE,
  n64: [b(0, "A"), b(1, "B"), b(12, "Z"), b(10, "L"), b(11, "R"), b(3, "Start"), ...DPAD, ...LSTICK,
    b(23, "C ↑"), b(22, "C ↓"), b(21, "C ←"), b(20, "C →")],
  arcade: [b(0, "Button 1"), b(8, "Button 2"), b(1, "Button 3"), b(9, "Button 4"), b(10, "Button 5"), b(11, "Button 6"),
    b(2, "Coin"), b(3, "Start"), ...DPAD],
  a2600: [b(0, "Fire"), b(2, "Select"), b(3, "Reset"), ...DPAD],
  ngp: [b(0, "A"), b(8, "B"), b(3, "Option"), ...DPAD], ngpc: [b(0, "A"), b(8, "B"), b(3, "Option"), ...DPAD],
  lynx: [b(0, "B"), b(8, "A"), b(10, "Option 1"), b(11, "Option 2"), b(3, "Pause"), ...DPAD],
};
export function buttonsFor(systemId) {
  return SYSTEM_BUTTONS[systemId] || RETRO_BUTTONS;
}

export const FF_KEYS = [
  { id: "none", name: "No button (menu only)" },
  { id: "select+rb", name: "Select + RB / R1" },
  { id: "select+rt", name: "Select + RT / R2" },
  { id: "r3", name: "Right stick click (R3)" },
  { id: "l3", name: "Left stick click (L3)" },
  { id: "rt", name: "RT / R2" },
];
export const FF_SPEEDS = [
  { id: "2", name: "2×" }, { id: "3", name: "3×" }, { id: "4", name: "4×" }, { id: "6", name: "6×" }, { id: "unlimited", name: "As fast as possible" },
];

export const MENU_COMBOS = [
  { id: "guide", name: "Guide / Home button" },
  { id: "select+start", name: "Hold Select + Start" },
  { id: "l3+r3", name: "Press L3 + R3" },
];

/** Per-system video defaults, used until the player picks their own. */
export const SYSTEM_VIDEO_DEFAULTS = {
  gb: { shader: "gameboy.glslp" },
};
/** Per-system core option defaults (same rule). */
export const SYSTEM_CORE_DEFAULTS = {
  gb: { gambatte_gb_colorization: "disabled" },   // plain greys in, so the LCD shader can map them to green
  // the real PlayStation boot (logo and sound) before every game, with the console's own licence text
  psx: { pcsx_rearmed_show_bios_bootlogo: "enabled_no_pcsx" },
};

export const DEFAULT_PREFS = {
  ui: { theme: "sunset", cardSize: 170, showTitles: true, sounds: true, tvMode: false, libView: "boxes" },   // libView: boxes | icons | details
  video: { shader: "disabled", aspect: "core", smooth: false, integer: false },
  audio: { volume: 0.8 },
  input: {
    layout: "positional", menuCombo: ["guide", "select+start"],
    custom: {}, // {player: {retroIndex: label}} for every system
    ffKey: "select+rb", ffMode: "toggle", ffSpeed: "3",
  },
  systems: {}, // per-system overrides: {shader, aspect, integer, coreOptions: {...}, controls: {player: {retroIndex: label}}}
  play: { autoResume: true, autoSaveOnExit: true },
  ra: { hardcore: true, popups: true },
  privacy: { allowWatch: true, showActivity: true },   // others may spectate my games (input sync, see player/watch.js)
};

export function mergePrefs(p) {
  const out = structuredClone(DEFAULT_PREFS);
  for (const k of Object.keys(out)) {
    if (p && typeof p[k] === "object" && !Array.isArray(p[k])) Object.assign(out[k], p[k]);
  }
  return out;
}

/** Gamepad label for each RetroPad slot of one player: layout, then the
 *  all-systems remap, then this system's remap. */
export function playerMapping(input, sysControls, p) {
  const layout = LAYOUTS[input.layout] || LAYOUTS.positional;
  return { ...layout, ...((input.custom || {})[p] || {}), ...((sysControls || {})[p] || {}) };
}

/** Build EmulatorJS `defaultControls` for 4 players. */
export function buildControls(input, sysControls) {
  const out = {};
  for (let p = 0; p < 4; p++) {
    out[p] = {};
    const map = playerMapping(input, sysControls, p);
    for (let i = 0; i < 24; i++) {
      const entry = {};
      if (p === 0 && KEYBOARD[i]) entry.value = KEYBOARD[i];
      if (map[i]) entry.value2 = map[i];
      out[p][i] = entry;
    }
    // 24-29 are EmulatorJS hotkeys (quick save/load, rewind, ...): deliberately unbound.
    for (let i = 24; i < 30; i++) out[p][i] = {};
  }
  return out;
}
