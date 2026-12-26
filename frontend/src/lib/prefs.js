import { styleOf } from "./padstyle.js";
import { baseId, bySystem } from "./japanese.js";
// User preferences (stored server-side per account) and the controller model.

export const THEMES = [
  // color
  { id: "sunset", name: "Chrome Sunset", group: "Color", colors: ["#2b4bff", "#4a8cff", "#9a5cff"] },
  { id: "neon", name: "Neon Night", group: "Color", colors: ["#8a00ff", "#ff2e97"] },
  { id: "vaporwave", name: "Vaporwave", group: "Color", colors: ["#01cdfe", "#b967ff", "#ff71ce"] },
  { id: "outrun", name: "Outrun", group: "Color", colors: ["#fd1d53", "#ff6c11", "#f9c80e"] },
  { id: "ocean", name: "Deep Ocean", group: "Color", colors: ["#0d5bd7", "#1f8fff", "#3ee0d0"] },
  { id: "mint", name: "Mint Circuit", group: "Color", colors: ["#19e3b1", "#3fa9ff"] },
  { id: "arcade", name: "Arcade Cabinet", group: "Color", colors: ["#ff3b30", "#ff8a00", "#ffcc00"] },
  { id: "crimson", name: "Crimson", group: "Color", colors: ["#8f0d22", "#e01e3c"] },
  { id: "royal", name: "Royal", group: "Color", colors: ["#5b2bd9", "#7b4dff", "#f5c84c"] },
  { id: "sakura", name: "Sakura", group: "Color", colors: ["#e0577f", "#ff8fab", "#ffc2d1"] },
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


// Shaders bundled with EmulatorJS (names must match its shader table), plus
// our own (registered in player/*Shader.js and player/crtHyllian.js).
export const SHADERS = [
  { id: "disabled", name: "None (sharp pixels)" },
  { id: "gameboy.glslp", name: "Game Boy dot matrix (Harlequin)", gb: true },
  { id: "gameboy-lcd.glslp", name: "Game Boy LCD (simple)", gb: true },
  { id: "gameboy-greens.glslp", name: "Game Boy greens (no grid)", gb: true },
  { id: "gba-agb001.glslp", name: "GBA LCD (original model)", systems: ["gba"] },
  { id: "gbc-lcd.glslp", name: "Game Boy Color LCD", systems: ["gbc"] },
  { id: "ngpc-lcd.glslp", name: "Neo Geo Pocket LCD", systems: ["ngp", "ngpc"] },
  { id: "gg-lcd.glslp", name: "Game Gear LCD", systems: ["gg"] },
  { id: "ws-lcd.glslp", name: "WonderSwan LCD", systems: ["ws"] },
  { id: "wsc-lcd.glslp", name: "WonderSwan Color LCD", systems: ["wsc"] },
  { id: "lynx-lcd.glslp", name: "Lynx LCD", systems: ["lynx"] },
  { id: "vb-led.glslp", name: "Virtual Boy LED", systems: ["vb"] },
  { id: "nds-lcd.glslp", name: "DS LCD", systems: ["nds"] },
  { id: "psp-lcd.glslp", name: "PSP LCD", systems: ["psp"] },
  { id: "crt-easymode.glslp", name: "CRT – Easymode" },
  { id: "crt-hyllian.glslp", name: "CRT – Hyllian" },
  { id: "crt-geom.glslp", name: "CRT – Curved screen" },
  { id: "sabr", name: "Smooth – SABR" },
  { id: "2xScaleHQ.glslp", name: "Smooth – 2xScaleHQ" },
  { id: "4xScaleHQ.glslp", name: "Smooth – 4xScaleHQ" },
  { id: "bicubic", name: "Smooth – Bicubic" },
  { id: "mix-frames", name: "Mix frames (LCD ghosting)" },
];

/** CRT shaders that were offered before the list was trimmed (2026-12-16): a player who
 *  picked one gets the nearest one still offered. */
const RETIRED_SHADERS = {
  "crt-aperture.glslp": "crt-easymode.glslp", "crt-mattias.glslp": "crt-easymode.glslp", "crt-lottes": "crt-easymode.glslp",
  "crt-zfast": "crt-easymode.glslp", "crt-beam": "crt-hyllian.glslp", "crt-caligari": "crt-hyllian.glslp", "crt-yeetron": "crt-easymode.glslp",
};
export const currentShader = (id) => RETIRED_SHADERS[id] || id;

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
const JOY = [{ i: 4, name: "Stick Up" }, { i: 5, name: "Stick Down" }, { i: 6, name: "Stick Left" }, { i: 7, name: "Stick Right" }];
const WS = [b(0, "B"), b(8, "A"), b(3, "Start"), b(4, "X Cursor Up"), b(5, "X Cursor Down"), b(6, "X Cursor Left"), b(7, "X Cursor Right"),
  b(13, "Y Cursor Up"), b(12, "Y Cursor Down"), b(10, "Y Cursor Left"), b(11, "Y Cursor Right"), b(2, "Turn the screen")];
const keypad = (slots) => Object.entries(slots).map(([i, key]) => b(+i, `Keypad ${key}`));
// Home computers: the joystick, with the rest of the pad kept for the emulator's own shortcuts
const computer = (named) => RETRO_BUTTONS.map((x) => ({ i: x.i, name: named[x.i] || JOY.find((j) => j.i === x.i)?.name || x.name }));
const GB = [b(0, "B"), b(8, "A"), b(2, "Select"), b(3, "Start"), ...DPAD];
export const SYSTEM_BUTTONS = {
  nes: GB, gb: GB, gbc: GB,
  // the core turns the disk over with L (cores/patches/fceumm.py)
  fds: [...GB.slice(0, 4), b(10, "Turn the disk over"), ...GB.slice(4)],
  gba: [...GB.slice(0, 2), b(10, "L"), b(11, "R"), ...GB.slice(2)],
  snes: SNES, nds: [...SNES, b(12, "L2 (mic/lid)")], vb: [b(0, "B"), b(8, "A"), b(10, "L"), b(11, "R"), b(2, "Select"), b(3, "Start"),
    b(4, "Left D-Pad Up"), b(5, "Left D-Pad Down"), b(6, "Left D-Pad Left"), b(7, "Left D-Pad Right"),
    b(23, "Right D-Pad Up"), b(22, "Right D-Pad Down"), b(21, "Right D-Pad Left"), b(20, "Right D-Pad Right")],
  md: GENESIS, segacd: GENESIS, "32x": GENESIS,
  sms: SMS, gg: SMS, sg1000: SMS,
  psx: PS1, psp: PS1.filter((x) => ![12, 13, 14, 15].includes(x.i) && x.i < 20),
  // the PS2 core and the app's RPCS3 pads (desktop play.rs) take the DualShock's buttons where they sit
  ps2: PS1, ps3: PS1,
  // Dolphin's core (DolphinLibretro/Input.cpp): Z on R, the triggers on L2/R2, the C-stick on the right stick
  gc: [b(8, "A"), b(0, "B"), b(9, "X"), b(1, "Y"), b(11, "Z"), b(12, "L"), b(13, "R"), b(3, "Start"), ...DPAD, ...LSTICK,
    b(23, "C-Stick Up"), b(22, "C-Stick Down"), b(21, "C-Stick Left"), b(20, "C-Stick Right")],
  // its Wii Remote, held upright (the core's default)
  wii: [b(8, "A"), b(0, "B"), b(9, "1"), b(1, "2"), b(3, "+"), b(2, "−"), b(15, "Home"), b(13, "Shake"), ...DPAD],
  // Flycast's core: the triggers on L2/R2
  dc: [b(0, "A"), b(8, "B"), b(1, "X"), b(9, "Y"), b(12, "L"), b(13, "R"), b(3, "Start"), ...DPAD, ...LSTICK],
  // the app's Cemu GamePad (desktop play.rs: by position, Nintendo's way round) and xemu's own pad
  wiiu: [b(8, "A"), b(0, "B"), b(9, "X"), b(1, "Y"), b(10, "L"), b(11, "R"), b(12, "ZL"), b(13, "ZR"), b(3, "+"), b(2, "−"),
    b(14, "L stick press"), b(15, "R stick press"), ...DPAD, ...LSTICK, ...RSTICK],
  // Eden's pads (desktop play.rs): by position, Nintendo's way round, as the Wii U's
  switch: [b(8, "A"), b(0, "B"), b(9, "X"), b(1, "Y"), b(10, "L"), b(11, "R"), b(12, "ZL"), b(13, "ZR"), b(3, "+"), b(2, "−"),
    b(14, "L stick press"), b(15, "R stick press"), ...DPAD, ...LSTICK, ...RSTICK],
  xbox: [b(0, "A"), b(8, "B"), b(1, "X"), b(9, "Y"), b(10, "White"), b(11, "Black"), b(12, "Left trigger"), b(13, "Right trigger"),
    b(2, "Back"), b(3, "Start"), b(14, "Left stick press"), b(15, "Right stick press"), ...DPAD, ...LSTICK, ...RSTICK],
  pce: PCE, tg16: PCE, pcecd: PCE, tgcd: PCE, sgx: PCE,
  n64: [b(0, "A"), b(1, "B"), b(12, "Z"), b(10, "L"), b(11, "R"), b(3, "Start"), ...DPAD, ...LSTICK,
    b(23, "C ↑"), b(22, "C ↓"), b(21, "C ←"), b(20, "C →")],
  dos: [b(0, "Button 1"), b(8, "Button 2"), b(1, "Button 3"), b(9, "Button 4"), b(10, "L"), b(11, "R"), b(2, "Select"), b(3, "Start"), ...DPAD, ...LSTICK],
  arcade: [b(0, "Button 1"), b(8, "Button 2"), b(1, "Button 3"), b(9, "Button 4"), b(10, "Button 5"), b(11, "Button 6"),
    b(2, "Coin"), b(3, "Start"), ...DPAD],
  a2600: [b(0, "Fire"), b(2, "Select"), b(3, "Reset"), ...JOY],
  a5200: [b(8, "Fire 1"), b(0, "Fire 2"), b(3, "Start"), b(2, "Pause"), ...JOY, ...keypad({ 13: 1, 12: 3, 15: 5, 14: 7, 10: 9, 11: 0, 1: "*", 9: "#" })],
  a7800: [b(0, "1"), b(8, "2"), b(2, "Select"), b(3, "Pause"), b(9, "Reset"), b(10, "Left difficulty"), b(11, "Right difficulty"), ...JOY],
  coleco: [b(0, "Left button"), b(8, "Right button"), ...JOY, ...keypad({ 1: 1, 9: 2, 10: 3, 11: 4, 12: 5, 13: 6, 14: 7, 15: 8, 3: "*", 2: "#" })],
  jaguar: [b(8, "A"), b(0, "B"), b(1, "C"), b(2, "Pause"), b(3, "Option"), ...DPAD, ...keypad({ 10: 1, 11: 2, 12: 3, 13: 4, 14: 5, 15: 6, 9: 0 })],
  saturn: [b(0, "A"), b(8, "B"), b(11, "C"), b(1, "X"), b(9, "Y"), b(10, "Z"), b(12, "L"), b(13, "R"), b(3, "Start"), ...DPAD],
  "3do": [b(1, "A"), b(0, "B"), b(8, "C"), b(10, "L"), b(11, "R"), b(2, "X (Stop)"), b(3, "P (Play)"), ...DPAD],
  pcfx: [b(8, "I"), b(0, "II"), b(9, "III"), b(1, "IV"), b(10, "V"), b(11, "VI"), b(2, "Select"), b(3, "Run"), b(12, "Mode 1"), b(13, "Mode 2"), ...DPAD],
  ws: WS, wsc: WS,
  c64: computer({ 0: "Fire" }), c128: computer({ 0: "Fire" }), vic20: computer({ 0: "Fire" }), plus4: computer({ 0: "Fire" }),
  amiga: computer({ 0: "Fire", 8: "Second fire" }), zxs: computer({ 8: "Fire", 0: "Up (jump)", 10: "Enter", 11: "Space", 2: "Keyboard" }),
  ngp: [b(0, "A"), b(8, "B"), b(3, "Option"), ...DPAD], ngpc: [b(0, "A"), b(8, "B"), b(3, "Option"), ...DPAD],
  lynx: [b(0, "B"), b(8, "A"), b(10, "Option 1"), b(11, "Option 2"), b(3, "Pause"), ...DPAD],
};
// (Japan's own machines, the Super Famicom say, use their western system's entries in the
// tables here unless they have their own: bySystem, lib/japanese.js)
export function buttonsFor(systemId) {
  return bySystem(SYSTEM_BUTTONS, systemId) || RETRO_BUTTONS;
}

/** Fast forward and rewind are bound like any button: a hotkey id is the standard-mapping
 *  buttons held together, by name, joined with "+" ("select+rb", "rt", "l3"). A lone button
 *  still reaches the game too: pick one the game doesn't use. */
export const HOTKEY_INDEX = {
  south: 0, east: 1, west: 2, north: 3, lb: 4, rb: 5, lt: 6, rt: 7, select: 8, start: 9, l3: 10, r3: 11,
  up: 12, down: 13, left: 14, right: 15,
};
/** The standard-mapping button numbers of a hotkey id (null: none, or not a hotkey). */
export function hotkeyButtons(id) {
  if (!id || id === "none") return null;
  const out = id.split("+").map((t) => HOTKEY_INDEX[t]);
  return out.every((i) => i !== undefined) ? out : null;
}
/** The hotkey id for buttons held together (standard-mapping numbers): Select first. */
export function hotkeyId(indices) {
  const names = Object.keys(HOTKEY_INDEX);
  return [...new Set(indices)].sort((a, b) => (a === 8 ? -1 : b === 8 ? 1 : a - b)).map((i) => names[i]).join("+");
}
export const FF_SPEEDS = [
  { id: "2", name: "2×" }, { id: "3", name: "3×" }, { id: "4", name: "4×" }, { id: "6", name: "6×" }, { id: "unlimited", name: "As fast as possible" },
];
/** Rewind speed is RetroArch's rewind granularity: how many frames each step goes back
 *  (a bigger step also keeps a longer history in the same memory). */
export const RW_SPEEDS = [
  { id: "1", name: "Slow (1×)" }, { id: "2", name: "Normal (2×)" }, { id: "4", name: "Fast (4×)" }, { id: "8", name: "Very fast (8×)" },
];
/** Systems whose save states are small enough to keep a rewind history every
 *  few frames without slowing the game. Disc systems, N64 and newer are left out.
 *  (Japan's own machines go by their western system: rewindSystem.) */
export const REWIND_SYSTEMS = new Set(["nes", "fds", "snes", "gb", "gbc", "gba", "vb", "sg1000", "sms", "md", "gg", "32x",
  "pce", "tg16", "sgx", "ngp", "ngpc", "ws", "wsc", "a2600", "a5200", "a7800", "lynx", "coleco"]);
export const rewindSystem = (systemId) => REWIND_SYSTEMS.has(baseId(systemId));
/** A player's settings for a system: its own, else (Japan's own machines) its western system's. */
export const sysPrefsOf = (prefs, systemId) => prefs?.systems?.[systemId] || prefs?.systems?.[baseId(systemId)];
/** Settings for a Japanese machine the player hasn't set up yet: a copy of its western system's
 *  (translation, text style, shader, controls...) but not its core options: those are the
 *  machine's own (the Mark III's FM sound, which a player may have turned off on the Master
 *  System), and a netplay guest gets exactly the host's (api_library _host_core_options). */
export function inheritedPrefs(prefs, systemId) {
  if (baseId(systemId) === systemId) return {};
  const { coreOptions, ...rest } = prefs?.systems?.[baseId(systemId)] || {};
  return structuredClone(rest);
}
/** The hotkey as it works on this kind of controller. The M30 has no triggers:
 *  LT and RT are its Z and C, which games use all the time, so a lone trigger
 *  becomes the shoulder button L or R there; held with Select on systems whose
 *  games use L and R (busy, see shouldersBusy). On other pads a lone
 *  trigger needs Select held too where it's in combo (see comboTriggers). */
export function hotkeyOn(id, style, busy = false, combo = []) {
  if (style !== "m30") return combo.includes(id) ? "select+" + id : id;
  return (busy ? { lt: "select+lb", rt: "select+rb" } : { lt: "lb", rt: "rb" })[id] || id;
}
/** Does this system use the M30's L or R, with the player's own bindings? */
export function shouldersBusy(input, sysControls, p, systemId) {
  const map = playerMapping(input, sysControls, p, "m30", systemId);
  return buttonsFor(systemId).some((b) => labelsOf(map[b.i]).some((l) => l === "LEFT_TOP_SHOULDER" || l === "RIGHT_TOP_SHOULDER"));
}
/** N64: the triggers (hotkey ids) its games use, with the player's own bindings.
 *  Z is pressed all the time, so it can't double as a lone hotkey. */
export function comboTriggers(input, sysControls, p, style, systemId) {
  if (systemId !== "n64") return [];
  const map = playerMapping(input, sysControls, p, style === "m30" ? "xbox" : style, systemId);
  const used = (label) => buttonsFor(systemId).some((b) => labelsOf(map[b.i]).includes(label));
  return [["lt", "LEFT_BOTTOM_SHOULDER"], ["rt", "RIGHT_BOTTOM_SHOULDER"]].filter(([, l]) => used(l)).map(([id]) => id);
}
/** Is this hotkey held on any of these pads? */
/** A button held down: an analog trigger only past halfway. (Edge's engine, which the
 *  desktop app uses on Windows, calls a trigger "pressed" at the lightest touch: a finger
 *  resting on RT kept fast forward on.) */
export const firm = (b) => !!b?.pressed && (typeof b.value !== "number" || b.value === 0 || b.value > 0.5);

export function hotkeyHeld(id, pads, busy = false, combo = []) {
  return pads.some((p) => {
    const want = hotkeyButtons(hotkeyOn(id, styleOf(p), busy, combo));
    return !!want && want.every((i) => firm(p.buttons[i]));
  });
}

export const MENU_COMBOS = [
  { id: "guide", name: "Guide / Home button" },
  { id: "select+start", name: "Hold Select + Start" },
  { id: "l3+r3", name: "Press L3 + R3" },
];

/** Console shells drawn around handheld games. The pictures are RetroArch's
 *  console-border photos (slang-shaders handheld/console-border/resources),
 *  which carry the makers' logos, so they are not part of RcadeStation: an
 *  admin downloads them (Settings › Systems, backend/app/borders.py) or puts
 *  them in data/media/overlays/handheld/. Without one, no shell.
 *  - alt:    a second picture to try when src isn't there (same geometry)
 *  Coordinates are in the picture's pixels:
 *  - screen: where the game goes (the border's 4x size, centered on its hole)
 *  - hole:   the opening in the picture (screen plus the LCD's blank margin)
 *  - view:   the part fitted to the window; the rest runs off the edges,
 *            so the game stays large while the bezel and plastic frame it
 *  - integer: always snap the game to a whole-number scale (for grid shaders)
 *  - fill:   never snap: the game fills the screen exactly (smooth-grid shaders)
 *  - portrait: the shell for games played with the console held upright
 *            (WonderSwan); same fields
 *  Borders from libretro's overlay-borders (Nosh01 1440 Plain, MIT) are
 *  2560x1440 and already framed on the screen, so their view is the whole picture.
 *  - lcd:    color of the blank LCD margin around the picture, per shader
 *            (the shader's lightest shade), "*" for the rest */
export const SHELLS = {
  gb: {
    src: "/media/overlays/handheld/dmg-border-square-4x.png",
    w: 3200, h: 1600,
    screen: { x: 1277, y: 516, w: 640, h: 576 },
    hole: { x: 1268, y: 504, w: 659, h: 600 },
    view: { x: 900, y: 200, w: 1400, h: 1130 },
    lcd: { "gameboy.glslp": "#a0aa05", "gameboy-lcd.glslp": "#a0c00f", "gameboy-greens.glslp": "#94a006", "*": "#ffffff" },
  },
  gba: {
    src: "/media/overlays/handheld/gba-border-square-4x.png",
    w: 3200, h: 1600,
    screen: { x: 1120, y: 480, w: 960, h: 640 },
    hole: { x: 1113, y: 474, w: 974, h: 653 },
    view: { x: 700, y: 300, w: 1800, h: 1040 },
    integer: true,   // always a whole-number scale: the LCD grid shader needs it
    lcd: { "gba-agb001.glslp": "#151a17", "*": "#0b0d0c" },   // the unlit panel around the picture is near-black
  },
  gbc: {
    src: "/media/overlays/handheld/color-border-square-4x.png",
    w: 3200, h: 1600,
    screen: { x: 1280, y: 512, w: 640, h: 576 },
    hole: { x: 1275, y: 508, w: 650, h: 585 },
    view: { x: 900, y: 280, w: 1400, h: 1050 },
    integer: true,
    lcd: { "*": "#121412" },
  },
  gg: {
    // the Game Gear's pixels are wider than tall: its 160x144 picture shows at 4:3
    src: "/media/overlays/handheld/gg-border-square-4x.png",
    w: 3200, h: 1600,
    screen: { x: 1215, y: 512, w: 768, h: 576 },
    hole: { x: 1209, y: 506, w: 781, h: 588 },
    view: { x: 820, y: 300, w: 1560, h: 1060 },
    integer: true,   // whole-number height: the rows of the LCD grid stay even
    lcd: { "*": "#1a1d22" },   // backlit glass around the picture: dark gray-blue
  },
  ws: {
    src: "/media/overlays/handheld/Bandai-WonderSwan-Horizontal-Bezel-16x9-2560x1440.webp",
    w: 2560, h: 1440,
    screen: { x: 660, y: 295, w: 1268, h: 815 },
    hole: { x: 649, y: 295, w: 1289, h: 815 },
    view: { x: 0, y: 0, w: 2560, h: 1440 },
    fill: true,
    lcd: { "*": "#969a60" },
    portrait: {
      src: "/media/overlays/handheld/Bandai-WonderSwan-Vertical-Bezel-16x9-2560x1440.webp",
      w: 2560, h: 1440,
      screen: { x: 811, y: 84, w: 815, h: 1268 },
      hole: { x: 811, y: 73, w: 815, h: 1289 },
      view: { x: 0, y: 0, w: 2560, h: 1440 },
      fill: true,
      lcd: { "*": "#969a60" },
    },
  },
  wsc: {
    src: "/media/overlays/handheld/Bandai-WonderSwan-Color-Horizontal-Bezel-16x9-2560x1440.webp",
    w: 2560, h: 1440,
    screen: { x: 660, y: 295, w: 1268, h: 815 },
    hole: { x: 649, y: 295, w: 1289, h: 815 },
    view: { x: 0, y: 0, w: 2560, h: 1440 },
    fill: true,
    lcd: { "*": "#121412" },
    portrait: {
      src: "/media/overlays/handheld/Bandai-WonderSwan-Color-Vertical-Bezel-16x9-2560x1440.webp",
      w: 2560, h: 1440,
      screen: { x: 811, y: 84, w: 815, h: 1268 },
      hole: { x: 811, y: 73, w: 815, h: 1289 },
      view: { x: 0, y: 0, w: 2560, h: 1440 },
      fill: true,
      lcd: { "*": "#121412" },
    },
  },
  nds: {
    // DSi XL render (Tatsuya79's handheld-border pack), drawn at exactly 4x DS
    // pixels around a 64-line screen gap: the player sets DeSmuME's gap to
    // `gap` while the border shows, so the hinge covers it. Both screens and
    // the gap are one hole; the game is whole-number scaled for the LCD grid.
    src: "/media/overlays/handheld/dsi-border.webp",
    w: 2240, h: 2320,
    screen: { x: 608, y: 264, w: 1024, h: 1792 },
    hole: { x: 597, y: 252, w: 1047, h: 1815 },
    view: { x: 160, y: 200, w: 1920, h: 1920 },   // a little of the rounded top/bottom runs off: 3x at 1440p
    integer: true,
    gap: 64,
    lcd: { "*": "#0d0f0e" },
  },
  psp: {
    // PSP-2000 photo; its 480x272 screen fills the glass at about 2.4x
    src: "/media/overlays/handheld/psp-border-clean.webp",   // silver trim repainted dark (L/R kept)
    alt: "/media/overlays/handheld/psp border.png",           // libretro's original, as downloaded
    w: 3200, h: 1600,
    screen: { x: 1017, y: 470, w: 1164, h: 660 },
    hole: { x: 1017, y: 468, w: 1164, h: 665 },
    view: { x: 620, y: 370, w: 1960, h: 880 },   // the grips run a little past the screen edges
    fill: true,
    lcd: { "*": "#0b0d0c" },
  },
  lynx: {
    src: "/media/overlays/handheld/Atari-Lynx-Horizontal-Bezel-16x9-2560x1440.webp",
    w: 2560, h: 1440,
    screen: { x: 606, y: 296, w: 1349, h: 860 },
    hole: { x: 606, y: 296, w: 1350, h: 860 },
    view: { x: 0, y: 0, w: 2560, h: 1440 },
    fill: true,
    lcd: { "*": "#0e1012" },
  },
  vb: {
    // the visor: red LEDs on black (its pixels aren't square on screen, so no whole-number scale)
    src: "/media/overlays/handheld/Nintendo-Virtual-Boy-Bezel-16x9-2560x1440.webp",
    w: 2560, h: 1440,
    screen: { x: 541, y: 319, w: 1480, h: 863 },
    hole: { x: 540, y: 284, w: 1481, h: 932 },
    view: { x: 0, y: 0, w: 2560, h: 1440 },
    fill: true,
    lcd: { "*": "#000000" },
  },
  ngpc: {
    src: "/media/overlays/handheld/ngpc-border-square-4x.png",
    w: 3200, h: 1600,
    screen: { x: 1280, y: 496, w: 640, h: 608 },
    hole: { x: 1277, y: 494, w: 646, h: 612 },
    view: { x: 900, y: 300, w: 1400, h: 960 },
    integer: true,
    lcd: { "*": "#121412" },
  },
  ngp: {
    src: "/media/overlays/handheld/ngpc-border-square-4x.png",
    w: 3200, h: 1600,
    screen: { x: 1280, y: 496, w: 640, h: 608 },
    hole: { x: 1277, y: 494, w: 646, h: 612 },
    view: { x: 900, y: 300, w: 1400, h: 960 },
    integer: true,
    lcd: { "*": "#121412" },
  },
};

/** Per-system video defaults, used until the player picks their own. */
export const SYSTEM_VIDEO_DEFAULTS = {
  gb: { shader: "gameboy.glslp", border: true },
  gba: { shader: "gba-agb001.glslp", border: true },
  gbc: { shader: "gbc-lcd.glslp", border: true },
  gg: { shader: "gg-lcd.glslp", border: true },
  ngp: { shader: "ngpc-lcd.glslp", border: true },
  ngpc: { shader: "ngpc-lcd.glslp", border: true },
  ws: { shader: "ws-lcd.glslp", border: true },
  wsc: { shader: "wsc-lcd.glslp", border: true },
  lynx: { shader: "lynx-lcd.glslp", border: true },
  vb: { shader: "vb-led.glslp", border: true },
  nds: { shader: "nds-lcd.glslp", border: true },
  psp: { shader: "psp-lcd.glslp", border: true },
};

// Systems that plugged into a CRT TV or monitor: they get CRT – Hyllian
// unless the player picked a shader of their own (globally or per system).
export const CRT_SHADER = "crt-hyllian.glslp";
export const CRT_SYSTEMS = new Set([
  "nes", "fds", "snes", "n64", "sg1000", "sms", "md", "segacd", "32x", "saturn", "psx", "ps2",
  "dc", "gc", "wii",
  "pce", "tg16", "pcecd", "tgcd", "sgx", "pcfx", "a2600", "a5200", "a7800", "jaguar", "coleco",
  "3do", "arcade", "c64", "c128", "vic20", "plus4", "pet", "amiga", "cpc", "zxs", "zx81", "msx",
]);

/** A phone or tablet: a touch screen and no mouse or trackpad. Asked as "nothing can hover",
 *  not "nothing is precise": a pen counts as a precise pointer, so Samsung's S Pen tablets and
 *  phones (the Galaxy Tab S4 says any-pointer: fine) would otherwise pass for desktops. */
export function touchOnly() {
  return typeof matchMedia === "function" && matchMedia("(pointer: coarse)").matches && !matchMedia("(any-hover: hover)").matches;
}

/** The video settings for one system: the global settings, then the console's
 *  defaults (handheld LCD looks and borders always; the CRT look only while
 *  the global shader is "Console default"), then this system's own choices. */
export function resolveVideo(video, systemId, sysPrefs, keys) {
  // Phones and tablets: no shader and no border unless the player picks them. A
  // small screen scales the game by odd amounts, and the scanline and LCD-grid
  // shaders then draw waves across it (Bug #5); a border shrinks the game further.
  const touch = touchOnly();
  const out = { ...video, ...(touch ? {} : bySystem(SYSTEM_VIDEO_DEFAULTS, systemId) || {}) };
  if (out.shader === "auto") out.shader = !touch && CRT_SYSTEMS.has(baseId(systemId)) ? CRT_SHADER : "disabled";
  for (const k of keys) if (sysPrefs?.[k] !== undefined) out[k] = sysPrefs[k];
  return out;
}
/** Per-system core option defaults (same rule). */
export const SYSTEM_CORE_DEFAULTS = {
  ws: { wswan_mono_palette: "wonderswan" },   // the real panel's gray tint
  nds: { desmume_pointer_type: "touch", desmume_num_cores: "1" },   // touch: a click taps the stylus right there; 1 core: the build has no threads
  vb: { vb_right_analog_to_digital: "enabled" },   // the right stick is the pad's right D-pad (off by default, leaving it on L2/R2/L3/R3)
  gb: { gambatte_gb_colorization: "disabled" },
  n64: { "mupen64plus-43screensize": "320x240" },   // native res: suits the CRT – Easymode default   // plain grays in, so the LCD shader can map them to green
  // the real PlayStation boot (logo and sound) before every game, with the console's own license text
  // no instruction-cache emulation: 16% less work a frame (Chrome, MediEvil II 4.07 -> 3.41 ms); the
  // Formula One games that need it keep it regardless (cores/patches/pcsx_rearmed.py)
  psx: { pcsx_rearmed_show_bios_bootlogo: "enabled_no_pcsx", pcsx_rearmed_icache_emulation: "disabled" },
  // a busy scene skips drawing a frame instead of running the sound dry (Saturn
  // needs 10-17 ms a frame in a browser, see ROADMAP "Saturn, smooth and then certified")
  saturn: { yabause_frameskip: "enabled" },
  // a Japanese console, as the Mark III was: its games' FM sound unit (YM2413) then plays
  // (the core's FM option is "auto": on for a Japanese Master System). The region is kept
  // off the game menu (ejs.js BLOCKED_OPTION); RetroAchievements hardcore forbids only PAL.
  mark3: { genesis_plus_gx_region_detect: "ntsc-j" },
  // Commodore tapes and disks load at real speed, minutes for a tape: run fast while the
  // tape or drive works and nothing plays (VICE's Automatic Load Warp, off by default)
  c64: { vice_autoloadwarp: "enabled" },
  vic20: { vice_autoloadwarp: "enabled" }, plus4: { vice_autoloadwarp: "enabled" },
  // player 2's pad is the CPC's second joystick (the keys 6 5 R T G F, where two-player games
  // read it); the core's "auto" puts both pads on joystick 1
  cpc: { cap32_retrojoy1: "joystick_port2" },
};
/** Lighter settings for phones and tablets (touch-only devices, the slowest ones), on top of the
 * above; desktops keep the full ones. Only the sound or picture changes, never the game. */
const TOUCH_CORE_DEFAULTS = {
  // sound filter 420 taps instead of 1157 (treble to 14 instead of 17.6 kHz, unheard on a tablet's
  // speaker): 8% less work a frame (Chrome, Farland Story FX 3.83 -> 3.53 ms). PC Engine's default.
  pcfx: { pcfx_resamp_quality: "0" },
  // the core's own title list draws 9 of the 3D games at 2x resolution and/or full-precision
  // shading (Alien vs Predator, Doom, I-War, Hover Strike, Missile Command 3D, Cybermorph,
  // Tempest 2000...); its "auto" can't take 2x back mid-game. Native picture instead: on the
  // Galaxy Tab S4, I-War 23 -> 60 fps, Alien vs Predator 30 -> 55, Doom 15 -> 19. Save states
  // are the same size and contents either way, so netplay with a desktop is unaffected.
  jaguar: { virtualjaguar_enhancement_profile: "performance" },
};
/** A system's entries in a table of options: its western system's (Japan's own machines),
 *  then its own on top. */
const withBase = (table, systemId) => ({ ...(baseId(systemId) !== systemId ? table[baseId(systemId)] : null), ...table[systemId] });
export function systemCoreDefaults(systemId) {
  const base = withBase(SYSTEM_CORE_DEFAULTS, systemId);
  return touchOnly() ? { ...base, ...withBase(TOUCH_CORE_DEFAULTS, systemId) } : base;
}

export const DEFAULT_PREFS = {
  ui: { theme: "sunset", cardSize: 170, showTitles: true, sounds: true, tvMode: false, libView: "boxes" },   // libView: boxes | icons | details (libViewPhone: the same, phones; unset = details)
  video: { shader: "auto", aspect: "core", smooth: false, integer: false, ambient: true, rev: 1 },   // ambient: a soft glow of the game fills the bars beside it   // shader "auto": the console's default look
  audio: { volume: 0.8 },
  input: {
    layout: "positional", menuCombo: ["guide", "select+start"], touchPad: "auto",
    custom: {}, // {player: {retroIndex: label}} for every system
    ffKey: "select+rb", ffMode: "toggle", ffSpeed: "3",
    rwKey: "none", rwSpeed: "2",   // rewind: off until a button is picked (it costs a little speed)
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
  // before "Console default" existed, saved prefs carried the old default
  // shader ("disabled") whether or not it was chosen: move those over once
  if (!p?.video?.rev && out.video.shader === "disabled") out.video.shader = "auto";
  out.video.shader = currentShader(out.video.shader);
  for (const sp of Object.values(out.systems || {})) if (sp?.shader) sp.shader = currentShader(sp.shader);
  return out;
}

/** A binding as a list of controller labels (a binding is one label or a list). */
export function labelsOf(v) {
  return Array.isArray(v) ? v.filter(Boolean) : v ? [v] : [];
}

// The 8BitDo M30 is a six-button Sega pad, so it gets its own defaults: where the
// console has the same buttons, each plays as itself. Its Z and C are on the
// trigger labels (see padfix.js).
const M = { A: "BUTTON_1", B: "BUTTON_2", C: "RIGHT_BOTTOM_SHOULDER", X: "BUTTON_3", Y: "BUTTON_4", Z: "LEFT_BOTTOM_SHOULDER",
  L: "LEFT_TOP_SHOULDER", R: "RIGHT_TOP_SHOULDER" };
const M30_GENESIS = { 1: M.A, 0: M.B, 8: M.C, 10: M.X, 9: M.Y, 11: M.Z, 12: M.L, 13: M.R };
const M30_SYSTEMS = {
  md: M30_GENESIS, segacd: M30_GENESIS, "32x": M30_GENESIS,
  saturn: { 0: M.A, 8: M.B, 11: M.C, 1: M.X, 9: M.Y, 10: M.Z, 12: M.L, 13: M.R },
  "3do": { 1: M.A, 0: M.B, 8: M.C, 13: M.X },
  // by position: III II I along the bottom, IV V VI above
  pcfx: { 9: M.A, 0: M.B, 8: M.C, 1: M.X, 10: M.Y, 11: M.Z, 12: M.L, 13: M.R },
  // buttons 1-4 on A B X Y, 5 and 6 on Z and C: punches above kicks in Capcom fighters
  arcade: { 10: M.Z, 11: M.C, 12: M.L, 13: M.R },
};

// Defaults for one console on every other pad. The N64's Z is a trigger under the
// right hand's grip: RT ("" = nothing on that slot).
const PAD_SYSTEMS = {
  // R takes the disk out: not on a shoulder, where fast forward (Select + RB) would press it too
  fds: { 11: "" },
  n64: { 12: "RIGHT_BOTTOM_SHOULDER", 13: "" },
  // the Sega six-button layout, as Genesis plays: A B C along the bottom (X A B),
  // X Y Z above (LB Y RB), L and R on the triggers. The core's own order put C
  // on RB (Bug: Shinobi Legions jumped with RB)
  saturn: { 0: "BUTTON_3", 8: "BUTTON_1", 11: "BUTTON_2", 1: "LEFT_TOP_SHOULDER", 9: "BUTTON_4",
            10: "RIGHT_TOP_SHOULDER", 12: "LEFT_BOTTOM_SHOULDER", 13: "RIGHT_BOTTOM_SHOULDER" },
};

/** Which saved remap a player's pad uses. The M30's buttons are laid out unlike
 *  any other pad's, so its remaps are kept apart from the rest. */
export function remapKey(p, style) {
  return style === "m30" ? `m30:${p}` : p;
}

/** Controller label(s) for each RetroPad slot of one player: layout, then the
 *  pad's own defaults for the system, then the all-systems remap, then this
 *  system's remap. A slot can hold a list: any of those buttons presses it.
 *  style: the player's controller (see styleOf in padstyle.js). */
export function playerMapping(input, sysControls, p, style, systemId) {
  // the SN30 Pro's letters already match the consoles' by position
  const layout = (style !== "sn30pro" && LAYOUTS[input.layout]) || LAYOUTS.positional;
  const own = bySystem(style === "m30" ? M30_SYSTEMS : PAD_SYSTEMS, systemId);
  const k = remapKey(p, style);
  return { ...layout, ...own, ...((input.custom || {})[k] || {}), ...((sysControls || {})[k] || {}) };
}

/** A system's remaps with one game's own on top (per player key), for playerMapping and
 *  buildControls. Kept in the system's prefs: gameControls = {gameId: {player: {retroIndex: label}}}. */
export function controlsFor(sysPrefs, gameId) {
  const sys = sysPrefs?.controls || {}, game = sysPrefs?.gameControls?.[gameId];
  if (!game) return sys;
  const out = { ...sys };
  for (const [k, v] of Object.entries(game)) out[k] = { ...(sys[k] || {}), ...v };
  return out;
}

/** Build EmulatorJS `defaultControls` for 4 players. EmulatorJS takes one
 *  controller button per slot (value2); further ones go in `extra`, which
 *  ejs.js handles (see patchMultiBind). styles: each player's controller. */
export function buildControls(input, sysControls, styles = [], systemId) {
  const out = {};
  for (let p = 0; p < 4; p++) {
    out[p] = {};
    const map = playerMapping(input, sysControls, p, styles[p], systemId);
    for (let i = 0; i < 24; i++) {
      const entry = {};
      if (p === 0 && KEYBOARD[i]) entry.value = KEYBOARD[i];
      const labels = labelsOf(map[i]);
      if (labels.length) entry.value2 = labels[0];
      if (labels.length > 1 && i < 16) entry.extra = labels.slice(1);
      out[p][i] = entry;
    }
    // 24-29 are EmulatorJS hotkeys (quick save/load, rewind, ...): deliberately unbound.
    for (let i = 24; i < 30; i++) out[p][i] = {};
  }
  return out;
}
