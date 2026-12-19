// Handheld LCD shaders: original code (GPL-3, part of RcadeStation), one
// template tuned per console, each kept brighter and cleaner than the real
// screen so games stay easy to play:
//  - color: optionally the muted, slightly cool response of an unlit panel,
//    after the public-domain "gba-color" profile by hunterk (libretro
//    slang-shaders, handheld/color), plus some extra darkening
//  - ghosting: a small part of the real panel's smear, a short trail over
//    the last three frames
//  - grid: one screen pixel of gap along the top and left of each LCD pixel,
//    faded out when the picture is small. The sharp grid needs a whole-number
//    scale, which the player keeps for those shaders (GRID_SHADERS); the
//    smooth (anti-aliased) grid works at any size, so the game can fill a
//    border's fixed screen.
//
// Written in RetroArch's GLSL shader format (works on WebGL 1 and 2).

/**
 * profile:  0..1, how much of the unlit-panel color response to apply
 * darken:   extra gamma for a dim screen
 * response: ghosting, 0 = none (the real panels were about 0.33 and up)
 * gap:      brightness of the gaps between pixels; 1 = no grid
 * smooth:   draw the grid anti-aliased (one screen pixel wide, spread over the
 *           neighbors) so it stays even when pixels aren't a whole number of
 *           screen pixels wide (the Game Gear's 1.2:1 pixels)
 * soft:     how much each pixel bleeds into its left and right neighbors
 * desat:    loss of saturation (washed-out panel)
 * lift:     how gray the blacks are (a backlit panel never goes fully black)
 * glow:     light spilling from bright pixels into their neighbors (LEDs)
 * rows:     the console's own screen height in pixels, for cores that may
 *           render above it (PSP: 272); the grid then follows the console's
 *           pixels, not the texture's. 0 = the texture's pixels
 */
function glsl({ profile, darken, response, gap, smooth = false, soft = 0, desat = 0, lift = 0, glow = 0, rows = 0 }) {
  const f = (v) => v.toFixed(3);
  return `
#if defined(VERTEX)
#if __VERSION__ >= 130
#define COMPAT_VARYING out
#define COMPAT_ATTRIBUTE in
#else
#define COMPAT_VARYING varying
#define COMPAT_ATTRIBUTE attribute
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
uniform vec2 OutputSize;
uniform vec2 TextureSize;
uniform vec2 InputSize;
uniform sampler2D Texture;
uniform sampler2D PrevTexture;
uniform sampler2D Prev1Texture;
uniform sampler2D Prev2Texture;
COMPAT_VARYING vec4 TEX0;

const float PROFILE = ${f(profile)};
const float DARKEN = ${f(darken)};
const float RESPONSE = ${f(response)};
const float GAP = ${f(gap)};
const float SOFT = ${f(soft)};
const float DESAT = ${f(desat)};
const float LIFT = ${f(lift)};
const float GLOW = ${f(glow)};
const float ROWS = ${f(rows)};

void main() {
    vec2 uv = TEX0.xy;

    // short LCD trail: each older frame pulls the color a little less
    vec3 c = COMPAT_TEXTURE(Texture, uv).rgb;
    c += (COMPAT_TEXTURE(PrevTexture, uv).rgb - c) * RESPONSE;
    c += (COMPAT_TEXTURE(Prev1Texture, uv).rgb - c) * RESPONSE * RESPONSE;
    c += (COMPAT_TEXTURE(Prev2Texture, uv).rgb - c) * RESPONSE * RESPONSE * RESPONSE;
    if (SOFT > 0.0) {   // a slightly blurry panel: borrow from the pixels either side
        vec2 dx = vec2(1.0 / TextureSize.x, 0.0);
        c = mix(c, 0.5 * (COMPAT_TEXTURE(Texture, uv - dx).rgb + COMPAT_TEXTURE(Texture, uv + dx).rgb), SOFT);
    }

    // the panel's color response, worked out in linear light
    vec3 lin = clamp(pow(c, vec3(2.2 + DARKEN)) * mix(1.0, 0.91, PROFILE), 0.0, 1.0);
    vec3 panel = vec3(dot(lin, vec3(0.905, 0.195, -0.10)),
                      dot(lin, vec3(0.10, 0.65, 0.25)),
                      dot(lin, vec3(0.1575, 0.1425, 0.70)));
    vec3 o = pow(clamp(mix(lin, panel, PROFILE), 0.0, 1.0), vec3(1.0 / 2.2));

    // washed-out, backlit panel: less saturation, grayish-blue blacks
    o = mix(o, vec3(dot(o, vec3(0.299, 0.587, 0.114))), DESAT);
    o = mix(LIFT * vec3(0.85, 0.95, 1.15), vec3(1.0), o);

    // pixel grid, in the console's pixels (k texture pixels each)
    float k = ROWS > 0.0 ? InputSize.y / ROWS : 1.0;
    float scale = OutputSize.y / (InputSize.y / k);
    float strength = clamp((scale - 2.0) / 2.0, 0.0, 1.0);
    vec2 cell = fract(uv * TextureSize / k);
    float inside;
    if (${smooth ? "true" : "false"}) {
        // a 1-pixel line centered on each pixel edge: a screen pixel whose center
        // is d screen pixels from the edge is covered by max(0, 1 - d) of it
        vec2 sc = OutputSize / (InputSize / k);
        vec2 d = min(cell, 1.0 - cell) * sc;
        vec2 line = max(vec2(0.0), 1.0 - d);
        inside = (1.0 - line.x) * (1.0 - line.y);
    } else {
        vec2 g = clamp(cell * scale, 0.0, 1.0);   // gap along the top and left edges
        inside = g.x * g.y;
    }
    o *= mix(1.0, mix(GAP, 1.0, inside), strength);

    if (GLOW > 0.0) {   // bright LEDs light up the gaps and pixels around them
        vec2 t = 1.0 / TextureSize;
        vec3 halo = COMPAT_TEXTURE(Texture, uv + vec2(t.x, 0.0)).rgb + COMPAT_TEXTURE(Texture, uv - vec2(t.x, 0.0)).rgb
                  + COMPAT_TEXTURE(Texture, uv + vec2(0.0, t.y)).rgb + COMPAT_TEXTURE(Texture, uv - vec2(0.0, t.y)).rgb;
        o = clamp(o + GLOW * (0.25 * halo + 0.5 * c), 0.0, 1.0);
    }

    FragColor = vec4(o, 1.0);
}
#endif
`;
}

/** The LCD shader for each handheld. grid: needs a whole-number scale. */
export const LCD_SHADERS = {
  // the first GBA (AGB-001): unlit, muted and dim
  "gba-agb001.glslp": { name: "GBA LCD (original model)", systems: ["gba"], grid: true,
    profile: 1, darken: 0.25, response: 0.12, gap: 0.62 },
  // Game Boy Color: the core already corrects the colors, so only the panel
  "gbc-lcd.glslp": { name: "Game Boy Color LCD", systems: ["gbc"], grid: true,
    profile: 0, darken: 0, response: 0.12, gap: 0.68 },
  // Neo Geo Pocket (Color): unlit like the GBA, a little less muted
  "ngpc-lcd.glslp": { name: "Neo Geo Pocket LCD", systems: ["ngp", "ngpc"], grid: true,
    profile: 0.5, darken: 0.15, response: 0.12, gap: 0.68 },
  // WonderSwan: a gray reflective panel (the core's "wonderswan" palette gives its tint)
  "ws-lcd.glslp": { name: "WonderSwan LCD", systems: ["ws"], grid: false,
    profile: 0, darken: 0, response: 0.15, gap: 0.7, smooth: true },
  // WonderSwan Color: unlit color panel, muted and a little dim
  "wsc-lcd.glslp": { name: "WonderSwan Color LCD", systems: ["wsc"], grid: false,
    profile: 0.6, darken: 0.15, response: 0.12, gap: 0.68, smooth: true },
  // Atari Lynx: backlit, soft and smeary, grayish blacks
  "lynx-lcd.glslp": { name: "Lynx LCD", systems: ["lynx"], grid: false,
    profile: 0, darken: 0, response: 0.2, gap: 0.7, smooth: true, soft: 0.12, desat: 0.1, lift: 0.06 },
  // Virtual Boy: red LEDs on black, glowing, with fine dark lines between them
  "vb-led.glslp": { name: "Virtual Boy LED", systems: ["vb"], grid: false,
    profile: 0, darken: 0, response: 0.08, gap: 0.55, smooth: true, glow: 0.18 },
  // Nintendo DS: two small unlit-ish panels, a touch muted
  "nds-lcd.glslp": { name: "DS LCD", systems: ["nds"], grid: true,
    profile: 0.4, darken: 0.1, response: 0.1, gap: 0.78 },
  // PSP: a sharp backlit TFT with fine pixels: a faint grid, a little smear
  // (the first model's slow panel), colors left alone
  "psp-lcd.glslp": { name: "PSP LCD", systems: ["psp"], grid: false,
    profile: 0, darken: 0, response: 0.1, gap: 0.86, smooth: true, rows: 272 },
  // Game Gear: backlit, soft and washed out, with grayish blacks and more
  // smear than the others; its 1.2:1 pixels get the anti-aliased grid
  "gg-lcd.glslp": { name: "Game Gear LCD", systems: ["gg"], grid: false,
    profile: 0, darken: 0, response: 0.2, gap: 0.6, smooth: true, soft: 0.16, desat: 0.14, lift: 0.08 },
};
export const GRID_SHADERS = Object.keys(LCD_SHADERS).filter((id) => LCD_SHADERS[id].grid);

/** Systems with an LCD shader. */
export const LCD_SYSTEMS = new Set(Object.values(LCD_SHADERS).flatMap((s) => s.systems));

/** Register the handheld LCD shaders with EmulatorJS (it reads shaders once, when it loads).
 *  smoothGrid: draw every grid anti-aliased (touch screens: the picture fills the
 *  screen at any scale instead of shrinking to a whole number). */
export function registerLcdShaders({ smoothGrid = false } = {}) {
  const extra = {};
  for (const [id, s] of Object.entries(LCD_SHADERS)) {
    const file = id.replace(".glslp", ".glsl");
    extra[id] = {
      shader: { type: "text", value: `shaders = 1\nshader0 = "${file}"\nfilter_linear0 = false\n` },
      resources: [{ name: file, type: "text", value: glsl(smoothGrid && s.grid ? { ...s, smooth: true } : s) }],
    };
  }
  window.EJS_shaders = { ...(window.EJS_shaders || {}), ...extra };
}
