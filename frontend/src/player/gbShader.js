// "Game Boy LCD": an original shader (GPL-3, part of RcadeStation) that makes a
// Game Boy picture look like the DMG's screen: the four greens of the original
// panel, and every pixel drawn as a dark square on the light-green backing, so
// fine gaps show between dark pixels like on the real LCD. The grid fades out
// when the picture is small, where it would only look like noise.
//
// Written in RetroArch's GLSL shader format (works on WebGL 1 and 2).

const GLSL = `
#if defined(VERTEX)
#if __VERSION__ >= 130
#define COMPAT_VARYING out
#define COMPAT_ATTRIBUTE in
#else
#define COMPAT_VARYING varying
#define COMPAT_ATTRIBUTE attribute
#endif
#ifdef GL_ES
#define COMPAT_PRECISION mediump
#else
#define COMPAT_PRECISION
#endif
COMPAT_ATTRIBUTE vec4 VertexCoord;
COMPAT_ATTRIBUTE vec4 TexCoord;
COMPAT_VARYING vec4 TEX0;
uniform mat4 MVPMatrix;
void main() {
    gl_Position = MVPMatrix * VertexCoord;
    TEX0.xy = TexCoord.xy;
}

#elif defined(FRAGMENT)
#ifdef GL_ES
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif
#define COMPAT_PRECISION mediump
#else
#define COMPAT_PRECISION
#endif
#if __VERSION__ >= 130
#define COMPAT_VARYING in
#define COMPAT_TEXTURE texture
out vec4 FragColor;
#else
#define COMPAT_VARYING varying
#define FragColor gl_FragColor
#define COMPAT_TEXTURE texture2D
#endif
uniform COMPAT_PRECISION vec2 OutputSize;
uniform COMPAT_PRECISION vec2 TextureSize;
uniform COMPAT_PRECISION vec2 InputSize;
uniform sampler2D Texture;
COMPAT_VARYING vec4 TEX0;

// the original DMG panel, darkest to lightest
const vec3 P0 = vec3(0.059, 0.188, 0.059);
const vec3 P1 = vec3(0.188, 0.384, 0.188);
const vec3 P2 = vec3(0.545, 0.675, 0.059);
const vec3 P3 = vec3(0.608, 0.737, 0.059);

vec3 dmg(float l) {
    if (l < 0.3333) return mix(P0, P1, l * 3.0);
    if (l < 0.6667) return mix(P1, P2, (l - 0.3333) * 3.0);
    return mix(P2, P3, (l - 0.6667) * 3.0);
}

void main() {
    vec2 px = TEX0.xy * TextureSize;                 // position in game pixels
    vec2 cell = fract(px);
    vec2 center = (floor(px) + 0.5) / TextureSize;
    vec3 src = COMPAT_TEXTURE(Texture, center).rgb;
    vec3 col = dmg(dot(src, vec3(0.299, 0.587, 0.114)));

    // screen pixels per game pixel: the grid needs room to show
    float scale = OutputSize.y / InputSize.y;
    float strength = clamp((scale - 2.0) / 3.0, 0.0, 1.0);
    float gap = clamp(0.55 / scale, 0.03, 0.12);     // gap width, in game pixels (about one screen pixel)
    float mx = smoothstep(0.0, gap, cell.x) * smoothstep(0.0, gap, 1.0 - cell.x);
    float my = smoothstep(0.0, gap, cell.y) * smoothstep(0.0, gap, 1.0 - cell.y);
    float inside = mix(1.0, mx * my, strength);

    // dark pixels sit on the light backing; gaps show the backing through
    vec3 backing = P3 * 1.03;
    vec3 outc = mix(backing, col, inside);

    // a faint shadow under each dark pixel, as on the real panel
    vec3 up = dmg(dot(COMPAT_TEXTURE(Texture, center - vec2(0.0, 1.0) / TextureSize).rgb, vec3(0.299, 0.587, 0.114)));
    float shadow = (1.0 - dot(up, vec3(0.333))) * 0.06 * strength * (1.0 - smoothstep(0.0, 0.5, cell.y));
    outc *= 1.0 - shadow;

    FragColor = vec4(outc, 1.0);
}
#endif
`;

export const GB_SHADER_ID = "gameboy-lcd.glslp";

/** "Game Boy greens": the same four-green mapping with no pixel grid, in the
 *  greens the link cable's second screen uses (LinkScreen.svelte), so both
 *  screens match. Clean flat pixels at any size. */
export const GB_GREENS_ID = "gameboy-greens.glslp";
const GREENS_GLSL = GLSL
  .replace("const vec3 P0 = vec3(0.059, 0.188, 0.059);", "const vec3 P0 = vec3(0.118, 0.235, 0.031);")
  .replace("const vec3 P1 = vec3(0.188, 0.384, 0.188);", "const vec3 P1 = vec3(0.224, 0.329, 0.051);")
  .replace("const vec3 P2 = vec3(0.545, 0.675, 0.059);", "const vec3 P2 = vec3(0.447, 0.537, 0.055);")
  .replace("const vec3 P3 = vec3(0.608, 0.737, 0.059);", "const vec3 P3 = vec3(0.580, 0.627, 0.024);")
  .replace("float strength = clamp((scale - 2.0) / 3.0, 0.0, 1.0);", "float strength = 0.0;");

/** "Game Boy dot matrix": a one-pass port of Harlequin's Game Boy Classic
 *  shader (GPL-3+), served from /shaders/gameboy/ with its paper texture. */
export const HARLEQUIN_ID = "gameboy.glslp";
const textures = {};

/** Put the shader textures into the emulator's file system (call once the game
 *  has started, before enabling a shader). EmulatorJS turns "base64" shader
 *  resources into a text string, which corrupts binary files, so we write them. */
export function writeShaderTextures(FS) {
  try { FS.mkdir("/shader"); } catch {}
  for (const [name, bytes] of Object.entries(textures)) FS.writeFile(`/shader/${name}`, bytes);
}

async function harlequin() {
  const base = "/shaders/gameboy/";
  const [glsl, bg] = await Promise.all([
    fetch(base + "gameboy-dmg.glsl").then((r) => { if (!r.ok) throw new Error("gameboy-dmg.glsl"); return r.text(); }),
    fetch(base + "background.png").then((r) => { if (!r.ok) throw new Error("background.png"); return r.arrayBuffer(); }),
  ]);
  textures["background.png"] = new Uint8Array(bg);
  return {
    shader: { type: "text", value: 'shaders = 1\nshader0 = "gameboy-dmg.glsl"\nfilter_linear0 = false\n'
      // no scale_type: the pass draws straight to the screen (an intermediate
      // framebuffer comes out black in this WebGL build)
      + 'textures = "BACKGROUND"\nBACKGROUND = "background.png"\nBACKGROUND_linear = true\n' },
    resources: [{ name: "gameboy-dmg.glsl", type: "text", value: glsl }],
  };
}

/** Register the Game Boy shaders with EmulatorJS (it reads them once, when it loads). */
export async function registerGbShader() {
  const extra = {
    [GB_SHADER_ID]: {
      shader: { type: "text", value: 'shaders = 1\nshader0 = "gameboy-lcd.glsl"\nfilter_linear0 = false\n' },
      resources: [{ name: "gameboy-lcd.glsl", type: "text", value: GLSL }],
    },
    [GB_GREENS_ID]: {
      shader: { type: "text", value: 'shaders = 1\nshader0 = "gameboy-greens.glsl"\nfilter_linear0 = false\n' },
      resources: [{ name: "gameboy-greens.glsl", type: "text", value: GREENS_GLSL }],
    },
  };
  try { extra[HARLEQUIN_ID] = await harlequin(); } catch (e) { console.warn("[shaders] Game Boy dot matrix unavailable:", e); }
  window.EJS_shaders = { ...(window.EJS_shaders || {}), ...extra };
}

/**
 * The color a Game Boy shader turns a picture color into, for drawing over the picture what
 * the shader can't see (live translation's English): null when shaderId isn't a Game Boy one.
 * Approximate (no grid, no paper), the colors are what matter.
 */
export function gbTint(shaderId) {
  const lum = (c) => (c[0] * 0.299 + c[1] * 0.587 + c[2] * 0.114) / 255;
  const ramp = (P) => (c) => {
    const l = lum(c), i = Math.min(2, Math.floor(l * 3)), t = l * 3 - i;
    return [0, 1, 2].map((k) => Math.round((P[i][k] + (P[i + 1][k] - P[i][k]) * t) * 255));
  };
  if (shaderId === GB_SHADER_ID) return ramp([[0.059, 0.188, 0.059], [0.188, 0.384, 0.188], [0.545, 0.675, 0.059], [0.608, 0.737, 0.059]]);
  if (shaderId === GB_GREENS_ID) return ramp([[0.118, 0.235, 0.031], [0.224, 0.329, 0.051], [0.447, 0.537, 0.055], [0.580, 0.627, 0.024]]);
  if (shaderId === HARLEQUIN_ID) {
    const bg = [160, 170, 5], ink = [29 * 160 / 255, 106 * 170 / 255, 107 * 5 / 255];   // its ink is FG x BG
    return (c) => { const l = lum(c); return [0, 1, 2].map((k) => Math.round(ink[k] + (bg[k] - ink[k]) * l)); };
  }
  return null;
}
