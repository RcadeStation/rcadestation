// The 3D view for NES games: an original renderer (GPL-3, part of RcadeStation).
//
// The game runs exactly as usual. Our FCEUmm build (cores/patches/fceumm.py)
// also hands over what the graphics chip drew, before it's flattened into a
// picture: the background, the sprites, and which artwork every background
// tile shows. Each NES pixel becomes a little column here, and a ray is traced
// through those columns for every screen pixel, with light and shadows.
//
// How deep a tile is, nobody has to say by hand: the view watches the game.
// Tiles that characters stand on or bump into are solid and stand out; tiles
// they pass in front of are scenery and lie flat. A game's profile (tiles set
// by hand) always wins over what was learnt.
//
// Purely visual: nothing is ever written to the game.

const W = 256, H = 240, COLS = 34;
const OFF = { frame: 0, sprHash: 4, line: 516, cell: 1476, bg: 66756, sp: 128196, sid: 189636 };

// what a tile can be, and how far it stands out (in NES pixels)
export const KINDS = { back: 0, scenery: 2, raised: 6, solid: 14, front: 20 };
const SPR_Z = 4, SPR_T = 7;           // where sprites stand, and how thick they are
const ZMAX = 31;                      // nothing is taller (heights are stored in 1/8 pixels in a byte)
const UNSURE = 5;                     // a tile nothing has touched yet
const MAX_TILES = 4096;

const VERT = `#version 300 es
void main() { vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2); gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0); }`;

const FRAG = `#version 300 es
precision highp float;
precision highp int;
uniform sampler2D uBg, uSp;      // rgb + height, rgb + where the sprite starts (0: no sprite)
uniform vec2 uRes;
uniform vec3 uEye;               // camera, in NES pixels (x right, y down, z towards you)
uniform mat3 uCam;
uniform vec4 uCrop;              // part of the picture shown: x0, y0, x1, y1
uniform float uPar, uFocal;      // pixel aspect, zoom
uniform int uSamples;
uniform bool uShadow;
uniform vec3 uVoid;              // around the scene
out vec4 outColor;

const float ZM = ${ZMAX}.0, THICK = ${SPR_T}.0;

struct Hit { float t; vec3 n; vec3 col; bool sprite; };

bool trace(vec3 o, vec3 d, int steps, out Hit hit) {
  vec3 inv = 1.0 / (d + vec3(equal(d, vec3(0.0))) * 1e-6);
  vec3 a = (vec3(uCrop.xy, 0.0) - o) * inv, b = (vec3(uCrop.zw, ZM) - o) * inv;
  vec3 lo = min(a, b), hi = max(a, b);
  float t = max(max(lo.x, lo.y), max(lo.z, 0.0)), tEnd = min(hi.x, min(hi.y, hi.z));
  if (t >= tEnd) return false;
  vec3 n = t == lo.x ? vec3(-sign(d.x), 0.0, 0.0) : t == lo.y ? vec3(0.0, -sign(d.y), 0.0) : vec3(0.0, 0.0, 1.0);
  vec3 p = o + d * (t + 1e-4);
  ivec2 c = ivec2(floor(p.xy)), st = ivec2(sign(d.xy));
  vec2 next = (vec2(c) + step(vec2(0.0), d.xy) - o.xy) * inv.xy, dt = abs(inv.xy);
  float tBack = d.z < 0.0 ? -o.z * inv.z : 1e9;
  for (int i = 0; i < steps; i++) {
    vec4 bg = texelFetch(uBg, c, 0), sp = texelFetch(uSp, c, 0);
    float t1 = min(min(next.x, next.y), tEnd + 1e-3);
    float z0 = o.z + d.z * t, z1 = o.z + d.z * t1;
    float best = 1e9;
    if (sp.a > 0.0) {
      float s0 = sp.a * 31.875, s1 = s0 + THICK;
      if (z0 > s0 && z0 < s1) { hit = Hit(t, n, sp.rgb, true); return true; }
      if (d.z < 0.0 && z0 >= s1 && z1 < s1) { best = (s1 - o.z) * inv.z; hit = Hit(best, vec3(0, 0, 1), sp.rgb, true); }
      if (d.z > 0.0 && z0 <= s0 && z1 > s0) { best = (s0 - o.z) * inv.z; hit = Hit(best, vec3(0, 0, -1), sp.rgb, true); }
    }
    float h = bg.a * 31.875;
    if (h > 0.0) {
      if (z0 < h) { hit = Hit(t, n, bg.rgb, false); return true; }
      if (d.z < 0.0 && z1 < h) { float q = (h - o.z) * inv.z; if (q < best) { best = q; hit = Hit(q, vec3(0, 0, 1), bg.rgb, false); } }
    }
    if (best < 1e8) return true;
    if (t1 >= tBack) { hit = Hit(tBack, vec3(0, 0, 1), bg.rgb, false); return true; }
    if (t1 >= tEnd) return false;
    t = t1;
    if (next.x < next.y) { next.x += dt.x; c.x += st.x; n = vec3(-float(st.x), 0.0, 0.0); }
    else { next.y += dt.y; c.y += st.y; n = vec3(0.0, -float(st.y), 0.0); }
    if (float(c.x) < uCrop.x || float(c.y) < uCrop.y || float(c.x) >= uCrop.z || float(c.y) >= uCrop.w) {
      if (tBack < 1e8) return false;
      return false;
    }
  }
  return false;
}

float tall(ivec2 c) {
  c = clamp(c, ivec2(uCrop.xy), ivec2(uCrop.zw) - 1);
  return texelFetch(uBg, c, 0).a * 31.875;
}

// light from the upper left, in front; corners next to something taller are darker
vec3 shade(vec3 o, vec3 d, Hit h) {
  vec3 L = normalize(vec3(-0.45, -0.75, 1.0)), p = o + d * h.t;
  float lit = max(dot(h.n, L), 0.0);
  if (uShadow && lit > 0.0) {
    Hit s;
    if (trace(p + h.n * 0.02 + L * 0.02, L, 40, s)) lit *= h.sprite ? 0.75 : 0.35;
  }
  float ao = 1.0;
  if (h.n.z > 0.5 && !h.sprite) {
    ivec2 c = ivec2(floor(p.xy));
    vec2 f = fract(p.xy);
    float z = p.z + 0.5;
    ao -= 0.22 * (1.0 - f.x) * step(z, tall(c - ivec2(1, 0))) + 0.22 * f.x * step(z, tall(c + ivec2(1, 0)));
    ao -= 0.22 * (1.0 - f.y) * step(z, tall(c - ivec2(0, 1))) + 0.22 * f.y * step(z, tall(c + ivec2(0, 1)));
  }
  // a face turned to you in full light keeps the game's own colour
  float k = h.n.z > 0.5 ? 0.45 + 0.55 * lit / L.z : 0.38 + 0.62 * lit;
  return h.col * k * ao;
}

void main() {
  vec3 sum = vec3(0.0);
  float n = float(uSamples);
  for (int i = 0; i < uSamples * uSamples; i++) {
    vec2 j = (vec2(float(i % uSamples), float(i / uSamples)) + 0.5) / n;
    vec2 q = (vec2(gl_FragCoord.x, uRes.y - gl_FragCoord.y) + (j - 0.5) * vec2(1.0, -1.0) - uRes * 0.5) / uRes.y;
    vec3 d = normalize(uCam * vec3(q, -uFocal));
    vec3 o = uEye;
    o.x = (o.x) / uPar; d.x /= uPar;
    Hit h;
    vec3 c = uVoid * (1.0 - 0.5 * dot(q, q));
    if (trace(o, d, 400, h)) c = shade(o, d, h);
    sum += c * c;
  }
  outColor = vec4(sqrt(sum / (n * n)), 1.0);
}`;

/** Can this page show the 3D view? (our core build, and WebGL 2) */
export function can3D(Module) {
  return !!Module?._rcade3d_ptr && typeof WebGL2RenderingContext !== "undefined";
}

/** Where the camera starts: turned a little and looking down a little (radians). */
export const CAMERAS = [
  { id: "diorama", name: "Diorama", yaw: -0.16, pitch: 0.3 },
  { id: "front", name: "Straight on", yaw: 0, pitch: 0.1 },
  { id: "high", name: "From above", yaw: 0, pitch: 0.62 },
  { id: "side", name: "From the side", yaw: -0.5, pitch: 0.24 },
];

export class Nes3D {
  /**
   * @param {object} Module  the running core
   * @param {HTMLCanvasElement} canvas  drawn over the game's own picture
   * @param {object} opts  { profile, learnt, samples, shadows, par }
   */
  constructor(Module, canvas, opts = {}) {
    this.M = Module;
    this.canvas = canvas;
    this.opts = { samples: 2, shadows: true, par: 8 / 7, sway: true, ...opts };
    this.yaw = 0; this.pitch = 0; this.zoom = 1;       // the player's own turn of the camera
    this.setCamera(opts.camera);
    this.quality = opts.touch ? 1 : 0;                 // steps down when the device can't keep up
    this.slow = 0;
    this.lastFrame = -1;
    this.frames = 0;
    // ---- what is known about each tile (artwork + palette)
    this.ids = new Map();
    this.n = 1;                                        // 0: no tile
    this.keys = new Uint32Array(MAX_TILES);
    this.over = new Float32Array(MAX_TILES);           // sprites in front of it
    this.touch = new Float32Array(MAX_TILES);          // sprites stopped at its edge
    this.score = new Float32Array(MAX_TILES);          // -1 scenery … 1 solid
    this.height = new Float32Array(MAX_TILES).fill(UNSURE);
    this.byHand = new Map();                           // key -> kind (the game's profile)
    this.links = new Map();                            // tiles seen side by side
    this.cellId = new Uint16Array(H * COLS);
    this.pxId = new Uint16Array(W * H);
    this.bgOut = new Uint32Array(W * H);
    this.spOut = new Uint32Array(W * H);
    this.wide = new Float32Array(64);                  // how much of the screen each flat colour covers
    this.load(opts.profile, opts.learnt);
    this.initGL();
    Module._rcade3d_enable(1);
    this.ptr = Module._rcade3d_ptr();
    this.palPtr = Module._rcade3d_palette();
    const tick = () => { if (this.dead) return; this.raf = requestAnimationFrame(tick); this.tick(); };
    this.raf = requestAnimationFrame(tick);
  }

  destroy() {
    this.dead = true;
    cancelAnimationFrame(this.raf);
    try { this.M._rcade3d_enable(0); } catch {}
    this.gl?.getExtension("WEBGL_lose_context")?.loseContext();
  }

  // ------------------------------------------------------------ camera
  setCamera(id) {
    const c = CAMERAS.find((x) => x.id === id) || CAMERAS[0];
    this.base = { yaw: c.yaw, pitch: c.pitch };
    this.reset();
  }
  reset() { this.yaw = 0; this.pitch = 0; this.zoom = 1; }
  turn(dx, dy) {
    this.yaw = Math.max(-0.95, Math.min(0.95, this.base.yaw + this.yaw + dx)) - this.base.yaw;
    this.pitch = Math.max(-0.35, Math.min(1.15, this.base.pitch + this.pitch + dy)) - this.base.pitch;
  }
  zoomBy(f) { this.zoom = Math.max(0.6, Math.min(3, this.zoom * f)); }
  /** Right stick turns the camera; pressing it in puts it back (L3 + R3 is the menu). */
  pads(dt) {
    for (const p of navigator.getGamepads?.() || []) {
      if (!p || p.mapping !== "standard") continue;
      const dz = (v) => (Math.abs(v || 0) < 0.18 ? 0 : v), x = dz(p.axes[2]), y = dz(p.axes[3]);
      if (x || y) this.turn(-x * dt * 1.6, y * dt * 1.2);
      if (p.buttons[11]?.pressed && !p.buttons[10]?.pressed) this.reset();
    }
  }

  // ------------------------------------------------------------ profile
  load(profile, learnt) {
    for (const [k, kind] of Object.entries(profile?.tiles || {})) if (kind in KINDS) this.byHand.set(parseInt(k, 16) >>> 0, kind);
    for (const [k, v] of Object.entries(learnt?.tiles || {})) {
      const id = this.idOf(parseInt(k, 16) >>> 0);
      if (!id) continue;
      [this.over[id], this.touch[id]] = v;
      this.score[id] = v[2] ?? 0;
      this.height[id] = this.target(id);
    }
  }
  /** What this session (and earlier ones) learnt, small enough to keep. */
  learnt() {
    const tiles = {};
    for (let i = 1; i < this.n; i++) {
      if (this.over[i] + this.touch[i] > 8 || Math.abs(this.score[i]) > 0.2)
        tiles[this.keys[i].toString(16)] = [Math.round(this.over[i]), Math.round(this.touch[i]), Math.round(this.score[i] * 100) / 100];
    }
    return { v: 1, tiles };
  }
  idOf(key) {
    let id = this.ids.get(key);
    if (id === undefined) {
      if (this.n >= MAX_TILES) return 0;
      id = this.n++;
      this.ids.set(key, id);
      this.keys[id] = key;
    }
    return id;
  }
  target(id) {
    const hand = this.byHand.get(this.keys[id]);
    if (hand) return KINDS[hand];
    const s = this.score[id];
    if (s > 0.25) return KINDS.solid;
    if (s < -0.25) return KINDS.scenery;
    return UNSURE;
  }

  // ------------------------------------------------------------ one game frame
  read() {
    const M = this.M, buf = M.HEAPU8.buffer, p = this.ptr;
    if (this.buf !== buf) {          // the core's memory can grow (and move)
      this.buf = buf;
      this.vFrame = new Uint32Array(buf, p, 1);
      this.vLine = new Uint8Array(buf, p + OFF.line, H * 4);
      this.vCell = new Uint32Array(buf, p + OFF.cell, H * COLS * 2);
      this.vBg = new Uint8Array(buf, p + OFF.bg, W * H);
      this.vSp = new Uint8Array(buf, p + OFF.sp, W * H);
      this.vSid = new Uint8Array(buf, p + OFF.sid, W * H);
      this.vPal = new Uint32Array(buf, this.palPtr, 1024);
    }
    const f = this.vFrame[0];
    if (f === this.lastFrame) return false;
    this.lastFrame = f;
    this.frames++;
    this.build();
    return true;
  }

  build() {
    const { vLine, vCell, vBg, vSp, vSid, vPal, cellId, pxId, bgOut, spOut, over, touch, height } = this;
    const raw = this.M._rcade3d_raw();
    // 1. name every background cell; measure flat colours (a sky or a black
    //    void is often painted with plain tiles instead of being left empty)
    const flat = new Uint16Array(64);
    for (let y = 0; y < H; y++) {
      for (let c = 0; c < COLS; c++) {
        const i = y * COLS + c, h = vCell[i * 2], info = vCell[i * 2 + 1];
        let id = 0;
        if (h) {
          const pal = (info >>> 18) & 3;
          if ((info >>> 20) & 1) {                          // one plain colour: known by that colour
            const which = (info >>> 21) & 3;
            if (which) {
              const x = Math.min(W - 1, Math.max(0, c * 8 - ((info >>> 15) & 7) + 3));
              const col = vBg[y * W + x] & 0x3f;
              flat[col]++;
              id = this.idOf(0xf1a70000 + (pal << 8) + col);
            }
          } else {
            // the same cell as the line above? (seven times out of eight)
            id = y && vCell[(i - COLS) * 2] === h && ((vCell[(i - COLS) * 2 + 1] >>> 18) & 3) === pal ? cellId[i - COLS]
              : this.idOf((h ^ Math.imul(pal + 1, 0x9e3779b1)) >>> 0);
          }
        }
        cellId[i] = id;
      }
    }
    const total = H * COLS;
    for (let c = 0; c < 64; c++) this.wide[c] += (flat[c] / total - this.wide[c]) * (this.frames < 5 ? 1 : 0.1);

    // 2. heights move gently to where they belong
    for (let i = 1; i < this.n; i++) {
      const t = this.target(i), d = t - height[i];
      height[i] = Math.abs(d) < 0.05 ? t : height[i] + d * 0.12;
    }

    // 3. the sprites: which are in front of raised ground (they step forward,
    //    whole character at a time), and what they tell about the tiles
    const lift = this.lift ||= new Float32Array(64), cover = this.cover ||= new Uint16Array(64);
    const x0 = this.x0 ||= new Int16Array(64), x1 = this.x1 ||= new Int16Array(64), y0 = this.y0 ||= new Int16Array(64), y1 = this.y1 ||= new Int16Array(64);
    lift.fill(0); cover.fill(0); x0.fill(999); x1.fill(-1); y0.fill(999); y1.fill(-1);
    const isBack = (id, col) => id === 0 || (this.keys[id] >>> 16 === 0xf1a7 && this.wide[col] > 0.18 && !this.byHand.has(this.keys[id]));
    for (let y = 0; y < H; y++) {
      for (let x = 0; x < W; x++) {
        const o = y * W + x, ci = y * COLS + ((x + ((vCell[(y * COLS + (x >> 3)) * 2 + 1] >>> 15) & 7)) >> 3);
        const b = vBg[o], id = (b & 0x40) ? 0 : cellId[ci];
        pxId[o] = id;
        const s = vSp[o];
        if (s & 0x80) continue;
        const n = vSid[o];
        if (x < x0[n]) x0[n] = x; if (x > x1[n]) x1[n] = x;
        if (y < y0[n]) y0[n] = y; if (y > y1[n]) y1[n] = y;
        if (id && !(s & 0x40) && !isBack(id, b & 0x3f)) {
          over[id]++;
          if (height[id] > SPR_Z - 1) { cover[n]++; if (height[id] > lift[n]) lift[n] = height[id]; }
        }
      }
    }
    // feet on the floor: a sprite that isn't rising or falling ends where a tile
    // begins (games often sink the feet a pixel or two into the ground)
    const feet = new Uint8Array(H), was = this.feet || feet;
    for (let n = 0; n < 64; n++) {
      const yb = y1[n];
      if (yb < 4 || yb >= H - 9) continue;
      feet[yb] = 1;
      if (!was[yb]) continue;
      for (let x = x0[n]; x <= x1[n]; x++) {
        const o = yb * W + x, id = pxId[o + W];
        if (!id || vSp[o] & 0xc0 || !(vSp[o + W] & 0x80) || isBack(id, vBg[o + W] & 0x3f)) continue;
        let in_ = 0;
        while (in_ < 4 && pxId[o - in_ * W] === id) in_++;
        if (in_ > 3) continue;                       // deep inside it: passing in front, not standing on it
        touch[id]++;
        over[id] -= in_;
      }
    }
    this.feet = feet;
    // sprites that touch form one character: it stands at one depth
    const root = this.root ||= new Uint8Array(64);
    for (let i = 0; i < 64; i++) root[i] = i;
    const find = (i) => { while (root[i] !== i) i = root[i]; return i; };
    for (let i = 0; i < 64; i++) if (x1[i] >= 0) for (let j = i + 1; j < 64; j++) {
      if (x1[j] < 0 || x0[i] > x1[j] + 2 || x0[j] > x1[i] + 2 || y0[i] > y1[j] + 2 || y0[j] > y1[i] + 2) continue;
      const a = find(i), b = find(j);
      if (a !== b) root[b] = a;
    }
    const z = this.z ||= new Float32Array(64), cv = this.cv ||= new Uint16Array(64);
    z.fill(0); cv.fill(0);
    for (let i = 0; i < 64; i++) if (x1[i] >= 0) { const r = find(i); cv[r] += cover[i]; if (lift[i] > z[r]) z[r] = lift[i]; }
    for (let i = 0; i < 64; i++) if (x1[i] >= 0) { const r = find(i); lift[i] = cv[r] > 12 ? Math.max(SPR_Z, z[r] + 0.5) : SPR_Z; }

    // 4. the two layers as textures: colour + height
    for (let y = 0; y < H; y++) {
      const hi = vLine[y * 4], em = vLine[y * 4 + 1], add = raw ? 256 + (em << 6) : hi;
      for (let x = 0; x < W; x++) {
        const o = y * W + x, b = vBg[o], s = vSp[o], id = pxId[o], bc = b & 0x3f;
        const rgb = vPal[add + bc];
        let h = 0;
        if (id && !isBack(id, bc)) {
          h = height[id];
          // sky showing through the gaps of something that isn't solid stays sky, but
          // only next to real sky: the same colour inside a wall or road belongs to it
          if (h < 9 && this.wide[bc] > 0.18 && (x && bgOut[o - 1] >>> 24 === 0 || y && bgOut[o - W] >>> 24 === 0)) h = 0;
        }
        bgOut[o] = ((rgb >>> 16) & 0xff) | (rgb & 0xff00) | ((rgb & 0xff) << 16) | (Math.min(255, h * 8) << 24);
        if (s & 0x80 || ((s & 0x40) && !(b & 0x40))) { spOut[o] = 0; continue; }
        const c2 = vPal[add + (s & 0x3f)];
        const zz = (s & 0x40) ? SPR_Z - 1 : Math.max(lift[vSid[o]], h && h < 12 ? h + 0.25 : 0);
        spOut[o] = ((c2 >>> 16) & 0xff) | (c2 & 0xff00) | ((c2 & 0xff) << 16) | (Math.min(255, zz * 8) << 24);
      }
    }
    // the void around the scene takes a hint of the backdrop's colour
    let best = 0;
    for (let c = 1; c < 64; c++) if (this.wide[c] > this.wide[best]) best = c;
    let o = 0, f = 0;
    for (let i = 40 * W; i < 200 * W; i += 37) if (vBg[i] & 0x40) { o = i; f++; }
    const v = f > 200 || this.wide[best] < 0.18 ? vPal[(raw ? 256 : vLine[480]) + (vBg[o] & 0x3f)] : vPal[(raw ? 256 : vLine[480]) + best];
    const to = [(v >>> 16) & 0xff, (v >>> 8) & 0xff, v & 0xff].map((x) => (x / 255) * 0.22);
    this.around = this.around ? this.around.map((x, i) => x + (to[i] - x) * 0.08) : to;
    if (this.frames % 8 === 0) this.neighbours();
    if (this.frames % 30 === 0) this.learn();
  }

  /** Tiles drawn side by side in one palette usually belong together (the
   *  ground under the ground, the rest of a bush): remember the pairs. */
  neighbours() {
    const { vCell, cellId, links } = this;
    for (let y = 0; y < H - 8; y++) for (let c = 1; c < COLS - 1; c++) {
      const i = y * COLS + c, info = vCell[i * 2 + 1];
      if (((info >>> 12) & 7) !== 4) continue;
      const a = cellId[i];
      if (!a) continue;
      for (const j of [i + 1, i + 8 * COLS]) {
        const b = cellId[j];
        if (!b || b === a || ((vCell[j * 2 + 1] >>> 18) & 3) !== ((info >>> 18) & 3)) continue;
        const k = a < b ? a * 65536 + b : b * 65536 + a;
        if (links.size < 20000 || links.has(k)) links.set(k, Math.min(40, (links.get(k) || 0) + 1));
      }
    }
  }

  /** Turn what was seen into "solid" or "scenery", and share it with neighbours. */
  learn() {
    const n = this.n, own = new Float32Array(n), conf = new Float32Array(n), score = this.score;
    for (let i = 1; i < n; i++) {
      const t = this.touch[i] * 6, o = this.over[i], sum = t + o;
      conf[i] = Math.min(1, sum / 150);
      own[i] = sum ? Math.max(-1, Math.min(1, ((t - o) / sum) * 1.5)) : 0;
    }
    for (let k = 0; k < 6; k++) {
      const num = new Float32Array(n), den = new Float32Array(n);
      for (const [key, w] of this.links) {
        const a = Math.floor(key / 65536), b = key & 65535, ww = w / 40;
        num[a] += ww * score[b]; den[a] += ww * Math.abs(score[b]);
        num[b] += ww * score[a]; den[b] += ww * Math.abs(score[a]);
      }
      for (let i = 1; i < n; i++) {
        const around = den[i] > 0.02 ? (num[i] / den[i]) * Math.min(1, den[i]) * 0.9 : 0;
        score[i] = own[i] * conf[i] + around * (1 - conf[i]);
      }
    }
  }

  // ------------------------------------------------------------ drawing
  initGL() {
    const gl = this.gl = this.canvas.getContext("webgl2", { alpha: false, antialias: false, powerPreference: "high-performance" });
    if (!gl) throw new Error("WebGL 2 is not available");
    const sh = (type, src) => {
      const s = gl.createShader(type);
      gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error("3D view shader: " + gl.getShaderInfoLog(s));
      return s;
    };
    const pr = this.prog = gl.createProgram();
    gl.attachShader(pr, sh(gl.VERTEX_SHADER, VERT));
    gl.attachShader(pr, sh(gl.FRAGMENT_SHADER, FRAG));
    gl.linkProgram(pr);
    if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) throw new Error("3D view shader: " + gl.getProgramInfoLog(pr));
    gl.useProgram(pr);
    this.u = {};
    for (const n of ["uBg", "uSp", "uRes", "uEye", "uCam", "uCrop", "uPar", "uFocal", "uSamples", "uShadow", "uVoid"]) this.u[n] = gl.getUniformLocation(pr, n);
    this.tex = [0, 1].map((i) => {
      const t = gl.createTexture();
      gl.activeTexture(gl.TEXTURE0 + i);
      gl.bindTexture(gl.TEXTURE_2D, t);
      gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA8, W, H);
      for (const p of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, p, gl.NEAREST);
      return t;
    });
    gl.uniform1i(this.u.uBg, 0);
    gl.uniform1i(this.u.uSp, 1);
    gl.bindVertexArray(gl.createVertexArray());
  }

  tick() {
    let fresh = false;
    try { fresh = this.read(); } catch (e) { if (!this.warned) console.warn("[3d]", e); this.warned = true; return; }
    const t = performance.now() / 1000, dt = Math.min(0.1, t - (this.lastT || t));
    this.lastT = t;
    this.pads(dt);
    // can't keep up? fewer samples per pixel first, then a smaller picture, then no shadows
    if (dt > 0.024 && dt < 0.1) this.slow++; else if (this.slow > 0) this.slow -= 0.25;
    if (this.slow > 45 && this.quality < 3) { this.quality++; this.slow = 0; }
    const c = this.canvas, px = Math.min(devicePixelRatio, 2) * (this.quality >= 2 ? 0.66 : 1);
    const w = Math.max(1, Math.round(c.clientWidth * px)), h = Math.max(1, Math.round(c.clientHeight * px));
    const sway = this.opts.sway ? Math.sin(t * 0.35) * 0.045 : 0;
    const view = [w, h, this.quality, this.base.yaw, this.base.pitch, this.yaw, this.pitch, this.zoom, sway.toFixed(4)].join();
    if (!fresh && view === this.view) return;
    this.view = view;
    if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
    this.draw(fresh, this.base.yaw + this.yaw + sway, this.base.pitch + this.pitch);
  }

  draw(fresh, yaw, pitch) {
    const { gl, u, canvas: c } = this, par = this.opts.par;
    if (fresh) {
      [this.bgOut, this.spOut].forEach((d, i) => {
        gl.activeTexture(gl.TEXTURE0 + i);
        gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, W, H, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(d.buffer));
      });
    }
    const crop = this.opts.crop || [0, 8, 256, 232];
    const hh = crop[3] - crop[1], ww = (crop[2] - crop[0]) * par, focal = 2.1;
    const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
    // camera axes in (x right, y down, z to the viewer): right, down, back
    const right = [cy, 0, -sy], back = [sy * cp, -sp, cy * cp];
    const down = [back[1] * right[2] - back[2] * right[1], back[2] * right[0] - back[0] * right[2], back[0] * right[1] - back[1] * right[0]].map((v) => v);
    const aspect = c.width / c.height, mid = [((crop[0] + crop[2]) / 2) * par, (crop[1] + crop[3]) / 2, 0];
    let dist = Math.max(hh, ww / aspect) * focal;
    // step back and aside until the whole scene is just in view
    for (let k = 0; k < 6; k++) {
      let l = 9, r = -9, t = 9, b = -9;
      for (let i = 0; i < 8; i++) {
        const v = [crop[i & 1 ? 2 : 0] * par - mid[0] - back[0] * dist, crop[i & 2 ? 3 : 1] - mid[1] - back[1] * dist, (i & 4 ? KINDS.solid : 0) - mid[2] - back[2] * dist];
        const dot = (a) => a[0] * v[0] + a[1] * v[1] + a[2] * v[2], zz = -dot(back);
        const X = (focal * dot(right)) / zz, Y = (focal * dot(down)) / zz;
        l = Math.min(l, X); r = Math.max(r, X); t = Math.min(t, Y); b = Math.max(b, Y);
      }
      const mx = ((l + r) / 2) * dist / focal, my = ((t + b) / 2) * dist / focal;
      for (let i = 0; i < 3; i++) mid[i] += right[i] * mx + down[i] * my;
      dist *= Math.max((r - l) / aspect, b - t) / 0.985;
    }
    dist /= this.zoom;
    gl.viewport(0, 0, c.width, c.height);
    gl.uniform2f(u.uRes, c.width, c.height);
    gl.uniform3f(u.uEye, mid[0] + back[0] * dist, mid[1] + back[1] * dist, mid[2] + back[2] * dist);
    gl.uniformMatrix3fv(u.uCam, false, [...right, ...down, ...back]);
    gl.uniform4f(u.uCrop, ...crop);
    gl.uniform1f(u.uPar, par);
    gl.uniform1f(u.uFocal, focal);
    gl.uniform1i(u.uSamples, this.quality ? 1 : this.opts.samples);
    gl.uniform1i(u.uShadow, this.opts.shadows && this.quality < 3 ? 1 : 0);
    const v = this.around || [0, 0, 0];
    gl.uniform3f(u.uVoid, v[0], v[1], v[2]);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
}
