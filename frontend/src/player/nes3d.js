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
// by hand) always wins over what was learned.
//
// Draw distance: the NES only ever shows one screen, so the view remembers
// the level as it scrolls by and lays what was passed out around the screen,
// fading into the distance. The scroll comes from the nametable address of
// every line, so status bars (scrolled differently) are left out on their own.
// A new room (a door, a pipe) no longer matches what was remembered: it
// starts again.
//
// Purely visual: nothing is ever written to the game.

import { W, H, COLS, OFF, hasCapture, useCapture } from "./r3d.js";

// what a tile can be, and how far it stands out (in NES pixels)
export const KINDS = { back: 0, scenery: 2, raised: 6, solid: 14, front: 20 };
const SPR_Z = 4, SPR_T = 7;           // where sprites stand, and how thick they are
const HS = 1.5;                       // heights are stored as h * HS in a byte
const ZMAX = 170;                     // so nothing is taller
const DEEP = 2.2;                     // side views: platforms reach this much further back
const UNSURE = 5;                     // a tile nothing has touched yet
const MAX_TILES = 4096;
const RING = 1024, RC = RING / 8;     // the remembered level: a 1024 x 1024 pixel ring, wrapped in both directions
const FAR_X = 384, FAR_Y = 240;       // how far it is drawn past the screen's edges
const NOWHERE = 0x7fffffff;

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
uniform vec4 uFloor;             // floor games: top line, bottom line, depth per line (0: none), buildings' depth
uniform bool uFarOn;             // draw distance
uniform vec4 uBox, uLive;        // whole scene, and the live screen in it
uniform sampler2D uFar;          // remembered level: rgb + 1 (ground) or 255 (a tile that stands up)
uniform highp usampler2D uFarId; // its tiles (65535: nothing known there)
uniform sampler2D uHeights;      // every tile's height * 8
uniform ivec2 uOff;              // the screen's top left corner in the ring
uniform int uSteps;
uniform bool uUpright;           // overhead scenes: characters stand up at their feet's line
uniform sampler2D uStand;        // at a character's feet: how tall it is / 255
out vec4 outColor;

const float ZM = ${ZMAX}.0, THICK = ${SPR_T}.0, HMAX = 255.0 / ${HS};

struct Hit { float t; vec3 n; vec3 col; bool sprite; };

bool live(ivec2 c) { return float(c.x) >= uLive.x && float(c.y) >= uLive.y && float(c.x) < uLive.z && float(c.y) < uLive.w; }

// the ground at one NES pixel: rgb + height / HMAX (none: nothing there, not even a floor)
vec4 ground0(ivec2 c, out bool none) {
  none = false;
  if (live(c)) return texelFetch(uBg, c, 0);
  none = true;
  if (!uFarOn) return vec4(0.0);
  ivec2 r = ((c + uOff) % ${RING} + ${RING}) % ${RING};
  uint id = texelFetch(uFarId, r >> 3, 0).r;
  vec4 p = texelFetch(uFar, r, 0);
  if (id == 65535u || p.a == 0.0) return vec4(0.0);
  none = false;
  float h = p.a > 0.5 ? texelFetch(uHeights, ivec2(int(id) % 64, int(id) / 64), 0).r * HMAX : 0.0;
  return vec4(p.rgb, h / HMAX);
}

// floor games (brawlers, racers): from the floor's top line down, every line is
// further forward; above it, the buildings stand out a little
float floorZ(float y) { return uFloor.w + (y - uFloor.x) * uFloor.z; }
bool onFloor(float y) { return uFloor.z > 0.0 && y >= uFloor.x && y < uFloor.y; }
vec4 ground(ivec2 c, out bool none) {
  vec4 g = ground0(c, none);
  if (uFloor.z > 0.0 && !none) {
    float y = float(c.y);
    if (onFloor(y)) g.a = floorZ(y) / HMAX;
    else if (y < uFloor.x && g.a > 0.0) g.a = max(g.a, uFloor.w / HMAX);
  }
  return g;
}

bool trace(vec3 o, vec3 d, int steps, out Hit hit) {
  vec3 inv = 1.0 / (d + vec3(equal(d, vec3(0.0))) * 1e-6);
  vec3 a = (vec3(uBox.xy, 0.0) - o) * inv, b = (vec3(uBox.zw, ZM) - o) * inv;
  vec3 lo = min(a, b), hi = max(a, b);
  float t = max(max(lo.x, lo.y), max(lo.z, 0.0)), tEnd = min(hi.x, min(hi.y, hi.z));
  if (t >= tEnd) return false;
  vec3 n = t == lo.x ? vec3(-sign(d.x), 0.0, 0.0) : t == lo.y ? vec3(0.0, -sign(d.y), 0.0) : vec3(0.0, 0.0, 1.0);
  vec3 p = o + d * (t + 1e-4);
  ivec2 c = ivec2(floor(p.xy)), st = ivec2(sign(d.xy));
  vec2 next = (vec2(c) + step(vec2(0.0), d.xy) - o.xy) * inv.xy, dt = abs(inv.xy);
  float tBack = d.z < 0.0 ? -o.z * inv.z : 1e9;
  for (int i = 0; i < steps; i++) {
    bool none;
    vec4 bg = ground(c, none), sp = live(c) ? texelFetch(uSp, c, 0) : vec4(0.0);
    float t1 = min(min(next.x, next.y), tEnd + 1e-3);
    float z0 = o.z + d.z * t, z1 = o.z + d.z * t1;
    float best = 1e9;
    if (uUpright) {
      // a standing character: a cut-out at the middle of its feet's line, as tall as it is
      float hs = live(c) ? texelFetch(uStand, c, 0).r * 255.0 : 0.0;
      if (hs > 0.0 && d.y != 0.0) {
        float tp = (float(c.y) + 0.5 - o.y) * inv.y, zp = o.z + d.z * tp;
        if (tp >= t - 1e-4 && tp <= t1 && zp >= 0.0 && zp < hs) {
          vec4 q = texelFetch(uSp, ivec2(c.x, c.y - int(zp)), 0);
          if (q.a > 0.0) { best = tp; hit = Hit(tp, vec3(0.0, -sign(d.y), 0.0), q.rgb, true); }
        }
      }
    } else if (sp.a > 0.0) {
      float s0 = sp.a * HMAX, s1 = s0 + THICK;
      if (z0 > s0 && z0 < s1) { hit = Hit(t, n, sp.rgb, true); return true; }
      if (d.z < 0.0 && z0 >= s1 && z1 < s1) { best = (s1 - o.z) * inv.z; hit = Hit(best, vec3(0, 0, 1), sp.rgb, true); }
      if (d.z > 0.0 && z0 <= s0 && z1 > s0) { best = (s0 - o.z) * inv.z; hit = Hit(best, vec3(0, 0, -1), sp.rgb, true); }
    }
    float h = bg.a * HMAX;
    if (h > 0.0) {
      if (z0 < h) { hit = Hit(t, n, bg.rgb, false); return true; }
      if (d.z < 0.0 && z1 < h) { float q = (h - o.z) * inv.z; if (q < best) { best = q; hit = Hit(q, vec3(0, 0, 1), bg.rgb, false); } }
    }
    if (best < 1e8) return true;
    if (t1 >= tBack && !none) { hit = Hit(tBack, vec3(0, 0, 1), bg.rgb, false); return true; }
    if (t1 >= tEnd) return false;
    t = t1;
    if (next.x < next.y) { next.x += dt.x; c.x += st.x; n = vec3(-float(st.x), 0.0, 0.0); }
    else { next.y += dt.y; c.y += st.y; n = vec3(0.0, -float(st.y), 0.0); }
    if (float(c.x) < uBox.x || float(c.y) < uBox.y || float(c.x) >= uBox.z || float(c.y) >= uBox.w) return false;
  }
  return false;
}

float tall(ivec2 c) {
  bool none;
  return ground(c, none).a * HMAX;
}

// light from the upper left, in front; corners next to something taller are darker
vec3 shade(vec3 o, vec3 d, Hit h) {
  vec3 L = normalize(vec3(-0.45, -0.75, 1.0)), p = o + d * h.t;
  if (h.sprite && uUpright) {
    // a standing character keeps the game's colors (it faces the camera, not the light)
    Hit s;
    return h.col * (uShadow && trace(p + vec3(0.0, 0.0, 0.05) + L * 0.05, L, 40, s) ? 0.8 : 1.0);
  }
  float lit = max(dot(h.n, L), 0.0);
  if (uShadow && lit > 0.0) {
    Hit s;
    if (trace(p + h.n * 0.02 + L * 0.02, L, 40, s)) lit *= h.sprite ? 0.75 : 0.35;
  }
  float ao = 1.0;
  bool fl = !h.sprite && onFloor(floor(p.y + 0.001));
  if (fl) { vec3 n = normalize(vec3(0.0, -uFloor.z, 1.0)); lit = max(dot(n, L), 0.0); if (uShadow && lit > 0.0) { Hit s; if (trace(p + n * 0.05 + L * 0.05, L, 60, s)) lit *= 0.55; } }
  if (h.n.z > 0.5 && !h.sprite && !fl) {
    ivec2 c = ivec2(floor(p.xy));
    vec2 f = fract(p.xy);
    float z = p.z + 0.5;
    ao -= 0.22 * (1.0 - f.x) * step(z, tall(c - ivec2(1, 0))) + 0.22 * f.x * step(z, tall(c + ivec2(1, 0)));
    ao -= 0.22 * (1.0 - f.y) * step(z, tall(c - ivec2(0, 1))) + 0.22 * f.y * step(z, tall(c + ivec2(0, 1)));
  }
  // a face turned to you in full light keeps the game's own color
  float k = fl ? 0.5 + 0.6 * lit : h.n.z > 0.5 ? 0.45 + 0.55 * lit / L.z : 0.38 + 0.62 * lit;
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
    if (trace(o, d, uSteps, h)) {
      c = shade(o, d, h);
      // the remembered level fades into the distance
      vec3 p = o + d * h.t;
      vec2 out2 = max(max(uLive.xy - p.xy, p.xy - uLive.zw), 0.0);
      float far = length(out2 / vec2(${FAR_X}.0, ${FAR_Y}.0));
      c = mix(c, uVoid, 0.75 * smoothstep(0.15, 1.1, far));
    }
    sum += c * c;
  }
  outColor = vec4(sqrt(sum / (n * n)), 1.0);
}`;

/** Can this page show the 3D view? (our core build, and WebGL 2) */
export function can3D(Module) {
  return hasCapture(Module) && typeof WebGL2RenderingContext !== "undefined";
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
   * @param {object} opts  { profile, learned, samples, shadows, par }
   */
  constructor(Module, canvas, opts = {}) {
    this.M = Module;
    this.canvas = canvas;
    this.opts = { samples: 2, shadows: true, par: 8 / 7, sway: true, far: true, ...opts };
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
    this.wide = new Float32Array(64);                  // how much of the screen each flat color covers
    // ---- the remembered level (draw distance)
    this.ringPx = new Uint32Array(RING * RING);        // color + 1 (ground) or 255 (stands up); 0: nothing
    this.ringId = new Uint16Array(RC * RC);            // tile of each 8 x 8 cell
    this.ringTx = new Int32Array(RC * RC).fill(NOWHERE);   // which cell of the level it holds
    this.ringTy = new Int32Array(RC * RC).fill(NOWHERE);
    this.ringOut = new Uint16Array(RC * RC);
    this.heightOut = new Uint8Array(MAX_TILES);
    this.rowKey = new Int32Array(H);
    this.hud = new Uint8Array(H);                      // lines that scrolled apart from the playfield (a status bar)
    this.w = null;                                     // the screen's place in the level: { x, y, sx, sy }
    this.liveX0 = 0;
    this.dirty = null;
    this.side = opts.side ? 1 : 0;                     // 0 seen from above … 1 seen from the side (eases over)
    this.sideTo = this.side;
    this.moveX = 0; this.moveY = 0;                    // how far the game scrolled each way
    // floor games: { kind: "road" | "street", top, bottom } once found; floorNow eases towards it
    this.ground = opts.ground || "auto";               // auto | floor | upright
    this.brawler = !!opts.brawler;                     // the game's genre says so
    this.floorSeen = null;
    this.roadRuns = [];
    this.roadAt = 0;
    this.floorNow = { top: 0, bottom: 0, slope: 0, base: 0 };
    // overhead scenes (map, town, dungeon seen from above): a 3/4 view
    this.stand = new Uint8Array(W * H);
    this.mapVote = new Float32Array(MAX_TILES);       // 0 … 1: seen while the screen scrolled up or down
    this.overhead = !!opts.overhead;                    // the game's genre suggests maps seen from above
    this.isMap = false;
    this.over3 = 0;                                     // 0 upright … 1 overhead (eases the camera over)
    this.vAt = -1e9;                                    // last frame the screen scrolled up or down
    this.restRate = 0;                                  // how often characters rest on a tile's top (gravity)
    this.load(opts.profile, opts.learned);
    this.initGL();
    this.release = useCapture(Module);
    this.ptr = Module._rcade3d_ptr();
    this.palPtr = Module._rcade3d_palette();
    const tick = () => { if (this.dead) return; this.raf = requestAnimationFrame(tick); this.tick(); };
    this.raf = requestAnimationFrame(tick);
  }

  destroy() {
    this.dead = true;
    cancelAnimationFrame(this.raf);
    this.release();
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
    this.pitch = Math.max(-1.25, Math.min(1.15, this.base.pitch + this.pitch + dy)) - this.base.pitch;
  }
  zoomBy(f) { this.zoom = Math.max(this.opts.far ? 0.3 : 0.6, Math.min(3, this.zoom * f)); }
  setFar(on) {
    this.opts.far = on;
    if (!on) this.zoom = Math.max(0.6, this.zoom);
    this.forget();
    this.view = null;
  }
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
  load(profile, learned) {
    if (learned && "side" in learned) this.side = this.sideTo = learned.side ? 1 : 0;
    if (learned?.floor) this.floorSeen = learned.floor;
    if (profile && "side" in profile) this.side = this.sideTo = profile.side ? 1 : 0;
    for (const [k, kind] of Object.entries(profile?.tiles || {})) if (kind in KINDS) this.byHand.set(parseInt(k, 16) >>> 0, kind);
    for (const [k, v] of Object.entries(learned?.tiles || {})) {
      const id = this.idOf(parseInt(k, 16) >>> 0);
      if (!id) continue;
      [this.over[id], this.touch[id]] = v;
      this.mapVote[id] = v[3] || 0;
      this.score[id] = v[2] ?? 0;
      this.height[id] = this.target(id);
    }
  }
  /** What this session (and earlier ones) learned, small enough to keep. */
  learned() {
    const tiles = {};
    for (let i = 1; i < this.n; i++) {
      if (this.over[i] + this.touch[i] > 8 || Math.abs(this.score[i]) > 0.2 || this.mapVote[i] > 0.1)
        tiles[this.keys[i].toString(16)] = [Math.round(this.over[i]), Math.round(this.touch[i]), Math.round(this.score[i] * 100) / 100, Math.round(this.mapVote[i] * 100) / 100];
    }
    return { v: 1, tiles, side: this.sideTo, floor: this.floorSeen };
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
  /** How far a kind of tile stands out. Side views (platformers, run and gun)
   *  get deep platforms: the floor a character runs on reaches well back. */
  depth(kind) {
    const k = KINDS[kind];
    return kind === "solid" || kind === "raised" ? k * (1 + (DEEP - 1) * this.side) : k;
  }
  target(id) {
    const hand = this.byHand.get(this.keys[id]);
    if (hand) return this.depth(hand);
    const s = this.score[id];
    if (this.over3 > 0.5) return s < -0.6 ? KINDS.scenery : KINDS.solid;   // seen from above: only what is walked on lies flat
    if (s > 0.25) return this.depth("solid");
    if (s < -0.25) return KINDS.scenery;
    return this.over3 > 0.5 ? 10 : UNSURE;              // seen from above, what nobody walks on is mostly in the way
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
    // 1. name every background cell; measure flat colors (a sky or a black
    //    void is often painted with plain tiles instead of being left empty)
    const flat = new Uint16Array(64);
    for (let y = 0; y < H; y++) {
      for (let c = 0; c < COLS; c++) {
        const i = y * COLS + c, h = vCell[i * 2], info = vCell[i * 2 + 1];
        let id = 0;
        if (h) {
          const pal = (info >>> 18) & 3;
          if ((info >>> 20) & 1) {                          // one plain color: known by that color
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
        this.restNow = 1;
      }
    }
    this.feet = feet;
    this.restRate += ((this.restNow ? 1 : 0) - this.restRate) * 0.01;
    this.restNow = 0;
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
    // where characters' feet are, over time (a floor game keeps them in a band low on the screen)
    const gx0 = this.gx0 ||= new Int16Array(64), gx1 = this.gx1 ||= new Int16Array(64), gy0 = this.gy0 ||= new Int16Array(64), gy1 = this.gy1 ||= new Int16Array(64);
    gx0.fill(999); gx1.fill(-1); gy0.fill(999); gy1.fill(-1);
    for (let i = 0; i < 64; i++) if (x1[i] >= 0) {
      const r = find(i);
      gx0[r] = Math.min(gx0[r], x0[i]); gx1[r] = Math.max(gx1[r], x1[i]); gy0[r] = Math.min(gy0[r], y0[i]); gy1[r] = Math.max(gy1[r], y1[i]);
    }
    if (this.floorNow.slope) {
      const F = this.floorNow;
      for (let i = 0; i < 64; i++) if (x1[i] >= 0) {
        const r = find(i), fy = Math.min(gy1[r], F.bottom - 1);
        lift[i] = fy >= F.top ? F.base + (fy - F.top) * F.slope - SPR_T / 2 : F.base + 1;
      }
    }
    const stand = this.stand;
    stand.fill(0);
    if (this.over3 > 0.5) for (let r = 0; r < 64; r++) {
      if (gx1[r] < 0) continue;
      const tall = Math.min(255, gy1[r] - gy0[r] + 1), o = gy1[r] * W;
      for (let x = gx0[r]; x <= gx1[r]; x++) if (tall > stand[o + x]) stand[o + x] = tall;
    }
    const fh = this.feetHist ||= new Float32Array(H);
    for (let r = 0; r < 64; r++) if (gx1[r] >= 0 && gy1[r] - gy0[r] >= 14 && gx1[r] - gx0[r] >= 7 && gy1[r] < 232) fh[gy1[r]] += 1;
    if (this.frames % 60 === 0) for (let y = 0; y < H; y++) fh[y] *= 0.97;

    // 4. the two layers as textures: color + height
    for (let y = 0; y < H; y++) {
      const hi = vLine[y * 4], em = vLine[y * 4 + 1], add = raw ? 256 + (em << 6) : hi;
      for (let x = 0; x < W; x++) {
        const o = y * W + x, b = vBg[o], s = vSp[o], id = pxId[o], bc = b & 0x3f;
        const rgb = vPal[add + bc];
        let h = 0;
        if (id && !isBack(id, bc)) {
          h = height[id];
          // sky showing through the gaps of something that isn't solid stays sky, but
          // only next to real sky: the same color inside a wall or road belongs to it
          if (h < 9 && this.wide[bc] > 0.18 && (x && bgOut[o - 1] >>> 24 === 0 || y && bgOut[o - W] >>> 24 === 0)) h = 0;
        }
        bgOut[o] = ((rgb >>> 16) & 0xff) | (rgb & 0xff00) | ((rgb & 0xff) << 16) | (Math.min(255, Math.round(h * HS)) << 24);
        if (s & 0x80 || ((s & 0x40) && !(b & 0x40))) { spOut[o] = 0; continue; }
        const c2 = vPal[add + (s & 0x3f)];
        const zz = this.over3 > 0.5 ? 1 : this.floorNow.slope ? lift[vSid[o]] : (s & 0x40) ? SPR_Z - 1 : Math.max(lift[vSid[o]], h && h < 12 ? h + 0.25 : 0);
        spOut[o] = ((c2 >>> 16) & 0xff) | (c2 & 0xff00) | ((c2 & 0xff) << 16) | (Math.min(255, Math.round(zz * HS)) << 24);
      }
    }
    // the void around the scene takes a hint of the backdrop's color
    let best = 0;
    for (let c = 1; c < 64; c++) if (this.wide[c] > this.wide[best]) best = c;
    let o = 0, f = 0;
    for (let i = 40 * W; i < 200 * W; i += 37) if (vBg[i] & 0x40) { o = i; f++; }
    const v = f > 200 || this.wide[best] < 0.18 ? vPal[(raw ? 256 : vLine[480]) + (vBg[o] & 0x3f)] : vPal[(raw ? 256 : vLine[480]) + best];
    const to = [(v >>> 16) & 0xff, (v >>> 8) & 0xff, v & 0xff].map((x) => (x / 255) * 0.22);
    this.around = this.around ? this.around.map((x, i) => x + (to[i] - x) * 0.08) : to;
    this.remember();
    this.findRoad();
    if (this.frames % 30 === 0) this.findStreet();
    if (this.frames % 10 === 0) this.findMap();
    const ov = this.isMap ? 1 : 0;
    this.over3 += (ov - this.over3) * 0.06;
    if (Math.abs(ov - this.over3) < 0.01) this.over3 = ov;
    this.easeFloor();
    this.side += (this.sideTo - this.side) * 0.02;
    if (Math.abs(this.sideTo - this.side) < 0.01) this.side = this.sideTo;
    if (this.frames % 8 === 0) this.neighbors();
    if (this.frames % 30 === 0) this.learn();
  }

  // ------------------------------------------------------------ floor games
  setGround(g) { this.ground = g; this.view = null; }

  /** Racing games bend the road by scrolling every line differently: a long run
   *  of such lines is the road, from the horizon down to the dashboard. */
  findRoad() {
    const { vCell } = this;
    let prev = -2, last = -99, start = -1, best = [0, 0];
    for (let y = 8; y < 232; y++) {
      const i = (y * COLS + 2) * 2, info = vCell[i + 1], a = info & 0xfff;
      // the line's scroll (a straight road only changes it up and down, a bend sideways too)
      const k = vCell[i] ? (((a >> 10) & 1) * 256 + (a & 31) * 8 + ((info >>> 15) & 7)) * 1024 +
        (((((a >> 11) & 1) * 240 + ((a >> 5) & 31) * 8 + ((info >>> 12) & 7) - y) % 480 + 480) % 480) : -1;
      if (k !== prev && prev !== -2) {
        if (y - last > 3) start = y;
        last = y;
        if (k !== -1 && last - start > best[1] - best[0]) best = [start, last];
      }
      prev = k;
    }
    const runs = this.roadRuns;
    const road = best[1] - best[0] >= 28;
    if (road) { runs.push(best); if (runs.length > 120) runs.shift(); this.roadAt = this.frames; }
    // a road seen for a few seconds stays (straights show less of it) until none for 20 s
    if (runs.length >= 90 && road && this.frames % 30 === 0) {
      const tops = runs.map((r) => r[0]).sort((a, b) => a - b), bottoms = runs.map((r) => r[1]).sort((a, b) => a - b);
      this.floorSeen = { kind: "road", top: tops[runs.length >> 3] - 2, bottom: bottoms[runs.length >> 1] + 1 };
    }
    if (this.frames - (this.roadAt ?? -1e9) > 1200) {
      runs.length = 0;
      if (this.floorSeen?.kind === "road") this.floorSeen = null;
    }
  }

  /** Brawlers: characters walk up and down a street low on the screen, a band of
   *  one main color with the buildings above it. Their feet never leave it. */
  findStreet() {
    if (this.floorSeen?.kind === "road") return;
    const f = this.feetHist;
    if (!f) return;
    let t = 0;
    for (let y = 0; y < H; y++) t += f[y];
    if (t < 400) return;
    const pc = (q) => { let a = 0; for (let y = 0; y < H; y++) { a += f[y]; if (a >= t * q) return y; } return H - 1; };
    const p5 = pc(0.05), p50 = pc(0.5), p95 = pc(0.95);
    // the floor's color: the most common one just above the feet
    const { vBg } = this, cnt = new Uint16Array(64);
    for (let y = Math.max(8, p50 - 6); y < p50; y++) for (let x = 0; x < W; x++) cnt[vBg[y * W + x] & 0x3f]++;
    let col = 0;
    for (let c = 1; c < 64; c++) if (cnt[c] > cnt[col]) col = c;
    // (only drawn tiles: the backdrop showing through, like a platformer's sky, is no floor)
    const frac = (y) => { let n = 0; for (let x = 0; x < W; x += 2) { const b = vBg[y * W + x]; n += (b & 0x3f) === col && !(b & 0x40) ? 1 : 0; } return n / 128; };
    const edge = (y, dy) => { let gap = 0; while (y + dy >= 8 && y + dy < 232 && gap < 5) { y += dy; gap = frac(y) < 0.3 ? gap + 1 : 0; } return y - dy * gap; };
    const top = edge(Math.min(p5, p50), -1), bottom = edge(Math.max(p95, p50), 1) + 1;
    // a street covers most of the width on most of its lines (a hill behind a platformer's hero doesn't)
    let cover = 0;
    for (let y = top; y < bottom; y++) cover += frac(y);
    cover /= Math.max(1, bottom - top);
    const ok = top >= 90 && bottom - top >= 24 && bottom - top <= 140 && p5 >= top - 4 && p95 <= bottom + 4 && frac(p50 - 2) > 0.4 && cover > 0.5;
    if (ok && (this.brawler || this.ground === "floor" || p95 - p5 >= 10)) this.floorSeen = { kind: "street", top, bottom };
    else if (this.floorSeen?.kind === "street" && !ok) this.floorSeen = null;
  }

  /** Overhead scenes: tiles seen while the screen scrolls up or down (in a game
   *  without gravity) belong to maps; a screen mostly made of them is one. A
   *  battle screen, a menu or a title never scrolls: it stays upright. */
  findMap() {
    if (this.ground === "upright" || this.floorNow.slope) { this.isMap = false; return; }
    if (this.ground === "overhead") { this.isMap = true; return; }
    const { cellId, mapVote, keys } = this;
    // evidence: the screen scrolls (a game whose genre says maps), or scrolls up
    // and down a good deal (any other game that isn't a side view)
    const scrolling = this.frames - this.vAt < 90 && this.side < 0.5 && this.sideTo < 0.5 &&
      (this.overhead || (this.moveY > 300 && this.moveY > this.moveX * 0.5));
    let all = 0, map = 0;
    for (let y = 12; y < 228; y += 8) for (let c = 1; c < COLS - 1; c += 2) {
      const id = cellId[y * COLS + c];
      if (!id || keys[id] >>> 16 === 0xf1a7) continue;
      if (scrolling) mapVote[id] = Math.min(1, mapVote[id] + 0.04);
      all++;
      if (mapVote[id] > 0.3) map++;
    }
    const f = all ? map / all : 0;
    if (f > 0.35) this.isMap = true;
    else if (f < 0.15) this.isMap = false;
  }

  /** The floor in use now: found or forced by the menu, eased in and out. */
  easeFloor() {
    let to = null;
    if (this.ground !== "upright") {
      to = this.floorSeen;
      if (!to && this.ground === "floor") to = { kind: "street", top: 128, bottom: 224 };
    }
    const F = this.floorNow;
    if (to) {
      const road = to.kind === "road", lines = Math.max(16, to.bottom - to.top);
      const want = Math.min(road ? 150 : 110, lines * (road ? 2.6 : 1.6)) / lines;
      if (!F.slope) { F.top = to.top; F.bottom = to.bottom; }
      F.top += (to.top - F.top) * 0.1; F.bottom += (to.bottom - F.bottom) * 0.1;
      F.base += ((road ? 0 : 14) - F.base) * 0.05;
      F.slope = F.slope + (want - F.slope) * 0.05;
      F.top = Math.round(F.top); F.bottom = Math.round(F.bottom);
    } else if (F.slope) {
      F.slope = F.slope < 0.02 ? 0 : F.slope * 0.92;
      F.base *= 0.92;
    }
  }

  // ------------------------------------------------------------ draw distance
  forget() {
    this.ringPx.fill(0); this.ringTx.fill(NOWHERE); this.ringTy.fill(NOWHERE);
    this.w = null;
    this.hud.fill(0);
    this.dirty = "all";
  }

  /** Where the playfield is in the level, and what it shows, into the ring. */
  remember() {
    const { vCell, vBg, bgOut, cellId, rowKey, ringPx, ringId, ringTx, ringTy } = this;
    // 1. the playfield's scroll: the one most lines share (a status bar has its own)
    const votes = new Map();
    let clip = 0;
    for (let y = 8; y < 232; y++) {
      rowKey[y] = -1;
      const i = (y * COLS + 2) * 2, info = vCell[i + 1], a = info & 0xfff, cy = (a >> 5) & 31;
      if (!vCell[i] || cy >= 30) continue;
      const sx = (((a >> 10) & 1) * 256 + (a & 31) * 8 - 16 + ((info >>> 15) & 7)) & 511;
      const sy = ((((a >> 11) & 1) * 240 + cy * 8 + ((info >>> 12) & 7) - y) % 480 + 480) % 480;
      const k = sy * 512 + sx;
      rowKey[y] = k;
      votes.set(k, (votes.get(k) || 0) + 1);
    }
    let key = -1, most = 0;
    for (const [k, n] of votes) if (n > most) { most = n; key = k; }
    if (most < 48) return;                             // no playfield (a blank or still screen)
    const sx = key & 511, sy = key >> 9;
    let w = this.w;
    if (!w) w = this.w = { x: sx, y: sy, sx, sy, moved: false };
    else {
      const dx = ((sx - w.sx + 128) & 255) - 128, dy = ((((sy - w.sy + 120) % 240) + 240) % 240) - 120;
      w.x += dx; w.y += dy; w.sx = sx; w.sy = sy;
      if (dx || dy) w.moved = true;
      if (dy || (dx && this.overhead)) this.vAt = this.frames;
      // mostly sideways scrolling: a side view
      this.moveX += Math.abs(dx); this.moveY += Math.abs(dy);
      if (this.moveX > 200 && this.moveX > this.moveY * 3 && !this.overhead) this.sideTo = 1;
      else if (this.moveY > 300 && this.moveY > this.moveX * 2) this.sideTo = 0;
    }
    if (!this.opts.far) return;
    // a status bar shares the playfield's scroll until the game scrolls (and again
    // every 512 pixels): nothing is kept before the screen has moved, and a line
    // that ever scrolled apart stays out for good
    const hud = this.hud;
    for (let y = 8; y < 232; y++) if (rowKey[y] !== key && rowKey[y] !== -1) hud[y] = 1;
    if (!w.moved) return;
    for (let y = 8; y < 232; y++) if (hud[y]) rowKey[y] = -1;
    // games that hide the leftmost 8 pixels (to hide their scrolling seams)
    for (let y = 8; y < 232; y++) {
      if (rowKey[y] !== key) continue;
      let a = 0, b = 0;
      for (let x = 0; x < 8; x++) { a += vBg[y * W + x] & 0x40 ? 1 : 0; b += vBg[y * W + x + 8] & 0x40 ? 1 : 0; }
      if (a === 8 && b < 8) clip++;
    }
    const x0 = this.liveX0 = clip > most / 3 ? 8 : 0;
    // 2. a new room? (most of the screen differs from what was remembered there;
    //    plain cells say nothing: sky and a black screen look alike)
    const plain = (id) => id === 0 || this.keys[id] >>> 16 === 0xf1a7;
    let seen = 0, differ = 0, busy = 0, all = 0;
    for (let y = 8; y < 232; y++) {
      if (rowKey[y] !== key || ((y + w.y) & 7) !== 4) continue;
      const fx = (vCell[(y * COLS + 2) * 2 + 1] >>> 15) & 7, wy = y + w.y, ry = wy & (RING - 1);
      for (let x = x0 + ((4 - (x0 + w.x)) & 7); x < W; x += 8) {
        const wx = x + w.x, rc = (ry >> 3) * RC + ((wx & (RING - 1)) >> 3);
        const id = cellId[y * COLS + ((x + fx) >> 3)];
        all++;
        if (!plain(id)) busy++;
        if (ringTx[rc] !== wx >> 3 || ringTy[rc] !== wy >> 3 || plain(id) && plain(ringId[rc])) continue;
        seen++;
        if (ringId[rc] !== id) differ++;
      }
    }
    if (busy < all * 0.06) return;                     // a nearly empty screen (between scenes): keep nothing
    if (seen > 60 && differ > seen * 0.4) {
      this.forget();
      return;
    }
    // 3. keep the playfield's ground (sprites are left out: they move on)
    let top = H, bottom = -1;
    for (let y = 8; y < 232; y++) {
      if (rowKey[y] !== key) continue;
      if (y < top) top = y; bottom = y;
      const fx = (vCell[(y * COLS + 2) * 2 + 1] >>> 15) & 7, wy = y + w.y, ry = wy & (RING - 1), cy = wy >> 3;
      for (let x = x0; x < W; x++) {
        const wx = x + w.x, rx = wx & (RING - 1), rc = (ry >> 3) * RC + (rx >> 3);
        if (ringTx[rc] !== wx >> 3 || ringTy[rc] !== cy) {
          ringTx[rc] = wx >> 3; ringTy[rc] = cy;
          for (let k = 0, p = (ry & ~7) * RING + (rx & ~7); k < 8; k++, p += RING) ringPx.fill(0, p, p + 8);
        }
        ringId[rc] = cellId[y * COLS + ((x + fx) >> 3)];
        const v = bgOut[y * W + x];
        ringPx[ry * RING + rx] = (v & 0xffffff) | (v >>> 24 ? 0xff000000 : 0x01000000);
      }
    }
    if (this.dirty !== "all") {
      const d = [w.x + x0, w.y + top, w.x + W, w.y + bottom + 1];
      const o = this.dirty;
      this.dirty = o ? [Math.min(o[0], d[0]), Math.min(o[1], d[1]), Math.max(o[2], d[2]), Math.max(o[3], d[3])] : d;
      if (this.dirty[2] - this.dirty[0] > RING || this.dirty[3] - this.dirty[1] > RING) this.dirty = "all";
    }
  }

  /** Which ring cells hold the part of the level around the screen now. */
  farIds() {
    const { w, ringId, ringTx, ringTy, ringOut } = this;
    const cx0 = Math.floor((w.x - FAR_X) / 8), cy0 = Math.floor((w.y - FAR_Y) / 8);
    for (let ry = 0; ry < RC; ry++) {
      const wy = cy0 + ((((ry - cy0) % RC) + RC) % RC);
      for (let rx = 0; rx < RC; rx++) {
        const i = ry * RC + rx, wx = cx0 + ((((rx - cx0) % RC) + RC) % RC);
        ringOut[i] = ringTx[i] === wx && ringTy[i] === wy ? ringId[i] : 0xffff;
      }
    }
    return ringOut;
  }

  /** Tiles drawn side by side in one palette usually belong together (the
   *  ground under the ground, the rest of a bush): remember the pairs. */
  neighbors() {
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

  /** Turn what was seen into "solid" or "scenery", and share it with neighbors. */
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
    for (const n of ["uBg", "uSp", "uRes", "uEye", "uCam", "uCrop", "uPar", "uFocal", "uSamples", "uShadow", "uVoid",
      "uFarOn", "uBox", "uLive", "uFar", "uFarId", "uHeights", "uOff", "uSteps", "uFloor", "uUpright", "uStand"]) this.u[n] = gl.getUniformLocation(pr, n);
    this.tex = [0, 1].map((i) => {
      const t = gl.createTexture();
      gl.activeTexture(gl.TEXTURE0 + i);
      gl.bindTexture(gl.TEXTURE_2D, t);
      gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA8, W, H);
      for (const p of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, p, gl.NEAREST);
      return t;
    });
    const more = (unit, fmt, w, h) => {
      const t = gl.createTexture();
      gl.activeTexture(gl.TEXTURE0 + unit);
      gl.bindTexture(gl.TEXTURE_2D, t);
      gl.texStorage2D(gl.TEXTURE_2D, 1, fmt, w, h);
      for (const p of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, p, gl.NEAREST);
      return t;
    };
    this.texFar = more(2, gl.RGBA8, RING, RING);
    this.texFarId = more(3, gl.R16UI, RC, RC);
    this.texHeights = more(4, gl.R8, 64, MAX_TILES / 64);
    this.texStand = more(5, gl.R8, W, H);
    gl.uniform1i(this.u.uBg, 0);
    gl.uniform1i(this.u.uSp, 1);
    gl.uniform1i(this.u.uFar, 2);
    gl.uniform1i(this.u.uFarId, 3);
    gl.uniform1i(this.u.uHeights, 4);
    gl.uniform1i(this.u.uStand, 5);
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
    const view = [w, h, this.quality, this.opts.far, this.over3, this.base.yaw, this.base.pitch, this.yaw, this.pitch, this.zoom, sway.toFixed(4)].join();
    if (!fresh && view === this.view) return;
    this.view = view;
    if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
    const o3 = this.over3 * this.over3 * (3 - 2 * this.over3);
    this.draw(fresh, this.base.yaw * (1 - o3) - 0.08 * o3 + this.yaw + sway, this.base.pitch * (1 - o3) - 0.82 * o3 + this.pitch);
  }

  draw(fresh, yaw, pitch) {
    const { gl, u, canvas: c } = this, par = this.opts.par, far = this.opts.far && !!this.w;
    if (fresh) {
      [this.bgOut, this.spOut].forEach((d, i) => {
        gl.activeTexture(gl.TEXTURE0 + i);
        gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, W, H, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(d.buffer));
      });
      if (far) this.upload();
      gl.activeTexture(gl.TEXTURE5);
      gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, W, H, gl.RED, gl.UNSIGNED_BYTE, this.stand);
    }
    gl.uniform1i(u.uUpright, this.over3 > 0.5 ? 1 : 0);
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
        const v = [crop[i & 1 ? 2 : 0] * par - mid[0] - back[0] * dist, crop[i & 2 ? 3 : 1] - mid[1] - back[1] * dist, (i & 4 ? Math.max(this.depth("solid"), this.floorNow.slope ? this.floorNow.base + (this.floorNow.bottom - this.floorNow.top) * this.floorNow.slope : 0) : 0) - mid[2] - back[2] * dist];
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
    gl.uniform1i(u.uFarOn, far ? 1 : 0);
    const F = this.floorNow;
    gl.uniform4f(u.uFloor, F.top, F.bottom, F.slope, F.base);
    gl.uniform4f(u.uLive, far ? this.liveX0 : crop[0], crop[1], crop[2], crop[3]);
    gl.uniform4f(u.uBox, ...(far ? [crop[0] - FAR_X, crop[1] - FAR_Y, crop[2] + FAR_X, crop[3] + FAR_Y] : crop));
    gl.uniform1i(u.uSteps, far ? 1100 : 400);
    if (far) gl.uniform2i(u.uOff, this.w.x & (RING - 1), this.w.y & (RING - 1));
    gl.uniform1f(u.uPar, par);
    gl.uniform1f(u.uFocal, focal);
    gl.uniform1i(u.uSamples, this.quality ? 1 : this.opts.samples);
    gl.uniform1i(u.uShadow, this.opts.shadows && this.quality < 3 ? 1 : 0);
    const v = this.around || [0, 0, 0];
    gl.uniform3f(u.uVoid, v[0], v[1], v[2]);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }

  /** The remembered level's new parts, its cells and every tile's height, to the GPU. */
  upload() {
    const { gl } = this, d = this.dirty;
    this.dirty = null;
    gl.activeTexture(gl.TEXTURE2);
    const px = new Uint8Array(this.ringPx.buffer);
    if (d === "all") gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, RING, RING, gl.RGBA, gl.UNSIGNED_BYTE, px);
    else if (d) {
      // a rectangle of the level is up to four pieces of the wrapped ring
      gl.pixelStorei(gl.UNPACK_ROW_LENGTH, RING);
      const cut = (a, b) => { const s = a & (RING - 1), n = b - a; return s + n <= RING ? [[s, n]] : [[s, RING - s], [0, n - (RING - s)]]; };
      for (const [x, wd] of cut(d[0], d[2])) for (const [y, ht] of cut(d[1], d[3])) {
        gl.pixelStorei(gl.UNPACK_SKIP_PIXELS, x);
        gl.pixelStorei(gl.UNPACK_SKIP_ROWS, y);
        gl.texSubImage2D(gl.TEXTURE_2D, 0, x, y, wd, ht, gl.RGBA, gl.UNSIGNED_BYTE, px);
      }
      gl.pixelStorei(gl.UNPACK_ROW_LENGTH, 0);
      gl.pixelStorei(gl.UNPACK_SKIP_PIXELS, 0);
      gl.pixelStorei(gl.UNPACK_SKIP_ROWS, 0);
    }
    gl.activeTexture(gl.TEXTURE3);
    gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, RC, RC, gl.RED_INTEGER, gl.UNSIGNED_SHORT, this.farIds());
    const ho = this.heightOut, h = this.height;
    for (let i = 0; i < this.n; i++) ho[i] = Math.min(255, Math.round(h[i] * HS));
    gl.activeTexture(gl.TEXTURE4);
    gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, 64, MAX_TILES / 64, gl.RED, gl.UNSIGNED_BYTE, ho);
  }
}
