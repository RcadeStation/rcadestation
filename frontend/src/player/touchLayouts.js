// On-screen controls for touchscreens, per system: only the buttons that
// console's controller had, named the way the console names them, each sent
// to the RetroPad slot the libretro core reads (see SYSTEM_BUTTONS in
// lib/prefs.js, which uses the same slots for remapping).
//
// A layout:
//   pad:     "dpad" (default), "stick" (analog only), "stick+dpad", or "joy8"
//            (an arcade stick: digital 8-way with roomy diagonals, drawn as a ball-top lever)
//   face:    the main buttons, as [slot, label], in the shape given by `shape`:
//              "one"     a single button
//              "pair"    two, set diagonally like a NES / Game Boy pad (first = lower left)
//              "row3"    three in a row (Genesis A B C)
//              "six"     two rows of three: first three on the bottom row, the rest above
//              "diamond" four: [top, left, right, bottom] (SNES X Y A B)
//              "n64"     A and B, with the four C buttons above them
//   pad2:    a second, smaller d-pad above the face buttons (WonderSwan Y, Virtual Boy right pad)
//   left / right: shoulder buttons in the top corners
//   center:  small buttons between the two sides (Select, Start, Mode…)
//   reset:   a console Reset switch (not a controller button: resets the game)
//   alt:     a variant the player can switch to in the menu (Genesis 6-button)
import { bySystem } from "../lib/japanese.js";

const B = 0, Y = 1, SEL = 2, START = 3, A = 8, X = 9, L = 10, R = 11, L2 = 12, R2 = 13, L3 = 14, R3 = 15;

const GB = { face: [[B, "B"], [A, "A"]], shape: "pair", center: [[SEL, "Select"], [START, "Start"]] };
const SNES = { face: [[X, "X"], [Y, "Y"], [A, "A"], [B, "B"]], shape: "diamond", left: [[L, "L"]], right: [[R, "R"]], center: [[SEL, "Select"], [START, "Start"]] };
const GENESIS3 = { face: [[Y, "A"], [B, "B"], [A, "C"]], shape: "row3", center: [[START, "Start"]] };
const GENESIS6 = { face: [[Y, "A"], [B, "B"], [A, "C"], [L, "X"], [X, "Y"], [R, "Z"]], shape: "six", center: [[SEL, "Mode"], [START, "Start"]] };
const GENESIS = { ...GENESIS3, alt: { name: "6-button pad", ...GENESIS6 } };
const PCE = { face: [[B, "II"], [A, "I"]], shape: "pair", center: [[SEL, "Select"], [START, "Run"]] };
const PS1 = { face: [[X, "△"], [Y, "□"], [A, "○"], [B, "✕"]], shape: "diamond", left: [[L2, "L2"], [L, "L1"]], right: [[R2, "R2"], [R, "R1"]], center: [[SEL, "Select"], [START, "Start"]] };
const NGP = { face: [[B, "A"], [A, "B"]], shape: "pair", center: [[START, "Option"]] };
const JOYSTICK = { face: [[B, "Fire"]], shape: "one" };

export const TOUCH_LAYOUTS = {
  nes: GB, fds: GB, gb: GB, gbc: GB,
  gba: { ...GB, left: [[L, "L"]], right: [[R, "R"]] },
  snes: SNES,
  nds: SNES,
  vb: { face: [[B, "B"], [A, "A"]], shape: "pair", pad2: [L2, L3, R2, R3], left: [[L, "L"]], right: [[R, "R"]], center: [[SEL, "Select"], [START, "Start"]] },
  md: GENESIS, segacd: GENESIS, "32x": GENESIS,
  sms: { face: [[B, "1"], [A, "2"]], shape: "pair", center: [[START, "Start"]], reset: true },
  gg: { face: [[B, "1"], [A, "2"]], shape: "pair", center: [[START, "Start"]] },
  sg1000: { face: [[B, "1"], [A, "2"]], shape: "pair", center: [[START, "Pause"]], reset: true },
  saturn: { face: [[B, "A"], [A, "B"], [R, "C"], [Y, "X"], [X, "Y"], [L, "Z"]], shape: "six", left: [[L2, "L"]], right: [[R2, "R"]], center: [[START, "Start"]] },
  psx: PS1,
  psp: { ...PS1, pad: "stick+dpad", left: [[L, "L"]], right: [[R, "R"]] },
  n64: { pad: "stick", face: [[B, "A"], [Y, "B"], [23, "C↑"], [21, "C←"], [20, "C→"], [22, "C↓"]], shape: "n64", left: [[L2, "Z"], [L, "L"]], right: [[R, "R"]], center: [[START, "Start"]] },
  pce: PCE, tg16: PCE, pcecd: PCE, tgcd: PCE, sgx: PCE,
  pcfx: { face: [[B, "II"], [A, "I"], [X, "III"], [Y, "IV"], [L, "V"], [R, "VI"]], shape: "six", center: [[SEL, "Select"], [START, "Run"]] },
  ngp: NGP, ngpc: NGP,
  ws: { face: [[B, "B"], [A, "A"]], shape: "pair", pad2: [13, 12, 10, 11], center: [[START, "Start"]] },
  wsc: { face: [[B, "B"], [A, "A"]], shape: "pair", pad2: [13, 12, 10, 11], center: [[START, "Start"]] },
  lynx: { face: [[B, "B"], [A, "A"]], shape: "pair", left: [[L, "Opt 1"]], right: [[R, "Opt 2"]], center: [[START, "Pause"]] },
  jaguar: { face: [[A, "A"], [B, "B"], [Y, "C"]], shape: "row3", center: [[SEL, "Pause"], [START, "Option"]] },
  "3do": { face: [[Y, "A"], [B, "B"], [A, "C"]], shape: "row3", left: [[L, "L"]], right: [[R, "R"]], center: [[SEL, "X"], [START, "P"]] },
  a2600: { ...JOYSTICK, center: [[SEL, "Select"], [START, "Reset"]] },
  a5200: { face: [[A, "1"], [B, "2"]], shape: "pair", center: [[START, "Start"]] },
  a7800: { face: [[B, "1"], [A, "2"]], shape: "pair", center: [[SEL, "Select"], [START, "Pause"]] },
  coleco: { face: [[B, "L"], [A, "R"]], shape: "pair" },
  arcade: { pad: "joy8", face: [[X, "4"], [Y, "3"], [A, "2"], [B, "1"]], shape: "diamond", left: [[L, "5"]], right: [[R, "6"]], center: [[SEL, "Coin"], [START, "Start"]] },
  c64: JOYSTICK, vic20: JOYSTICK, plus4: JOYSTICK,
  amiga: { face: [[B, "Fire"], [A, "2"]], shape: "pair" },
  dos: { face: [[X, "3"], [Y, "4"], [A, "2"], [B, "1"]], shape: "diamond", left: [[L, "L"]], right: [[R, "R"]], center: [[SEL, "Select"], [START, "Start"]] },
};

/** The layout for a system; `variant` = true picks its alternative (Genesis
 *  6-button). Fighting games get the arcade stick instead of the d-pad on every
 *  console (N64 keeps its analog stick, which its games read). */
export function touchLayout(systemId, variant = false, fighting = false) {
  let t = bySystem(TOUCH_LAYOUTS, systemId) || SNES;     // (Japan's own machines: their western system's)
  if (variant && t.alt) t = { ...t, ...t.alt };
  if (t.pad !== "stick" && fighting) t = { ...t, pad: "joy8" };
  return t;
}
