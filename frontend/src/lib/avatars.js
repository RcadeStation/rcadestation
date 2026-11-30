// Avatars: generated retro pixel critters (no image files, no licensing) and
// the console controller icons on a coloured badge.
//   "inv:<seed>:<color>"   pixel critter from a seed
//   "pad:<system>:<color>" controller icon
// <color> indexes COLORS.

export const COLORS = [
  "#ff4d6d", "#ff7a3d", "#ffb020", "#ffd84d", "#a3e635", "#3ee6a0", "#22d3ee", "#4d9bff",
  "#6c63ff", "#a35bff", "#e057ff", "#ff5cc8", "#f4f4f5", "#94a3b8", "#c9a27a", "#39ff7a",
];

function hash(str) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) h = Math.imul(h ^ str.charCodeAt(i), 16777619);
  return h >>> 0;
}

function rng(seed) {
  let a = seed;
  return () => {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** 8×8 mirrored sprite with eyes, as a list of [x, y] cells. */
export function critterCells(seed) {
  const r = rng(hash(String(seed)));
  const W = 8, H = 8, half = W / 2;
  const cells = new Set();
  for (let y = 0; y < H; y++) {
    for (let x = 0; x < half; x++) {
      // denser toward the middle so sprites read as a body, not noise
      const p = 0.38 + (x / half) * 0.25 - (y === 0 || y === H - 1 ? 0.12 : 0);
      if (r() < p) { cells.add(`${x},${y}`); cells.add(`${W - 1 - x},${y}`); }
    }
  }
  // solid core and a pair of eyes
  const eyeY = 2 + Math.floor(r() * 2);
  for (let y = 2; y < 6; y++) { cells.add(`3,${y}`); cells.add(`4,${y}`); }
  for (let x = 1; x < 7; x++) cells.add(`${x},${eyeY}`);
  cells.delete(`2,${eyeY}`); cells.delete(`5,${eyeY}`);
  // legs
  const leg = 1 + Math.floor(r() * 2);
  cells.add(`${leg},7`); cells.add(`${W - 1 - leg},7`);
  return [...cells].map((c) => c.split(",").map(Number));
}

export function parseAvatar(a) {
  if (!a) return null;
  const [kind, id, color] = a.split(":");
  if (kind === "img") return { kind, url: `/media/avatars/${id}.webp?v=${color}`, color: COLORS[7] };
  return { kind, id, color: COLORS[Number(color) % COLORS.length] || COLORS[0] };
}

// Picker sets
export const CRITTERS = Array.from({ length: 192 }, (_, i) => `inv:c${i}:${i % COLORS.length}`);
export const PAD_SYSTEMS = ["nes", "snes", "n64", "gb", "gbc", "gba", "nds", "vb", "fds", "sms", "md", "gg", "segacd", "32x", "saturn", "sg1000",
  "psx", "psp", "pce", "tg16", "pcecd", "tgcd", "sgx", "pcfx", "ngp", "ngpc", "ws", "wsc", "a2600", "a5200", "a7800", "lynx", "jaguar", "coleco",
  "3do", "arcade", "c64", "vic20", "plus4", "amiga"];
