// The watch page's CRT: a WebGL2 port of the generated bezel, frame and
// screen reflections of HyperspaceMadness's Mega Bezel Reflection Shader
// (libretro slang-shaders, bezel/Mega_Bezel/shaders/base: reflection.inc,
// blur-outside-screen.inc, bezel-images.inc, common/common-functions.inc,
// common/helper-functions.inc), with its default parameter values.
//
//   Mega Bezel - Copyright (C) 2019-2022 HyperspaceMadness
//   https://github.com/HyperspaceMadness/Mega_Bezel
//   Licensed under the GNU General Public License v3 (or later), like
//   RcadeStation. HSM_GetCornerMask is borrowed by Mega Bezel from cgwg's
//   crt-geom (GPL).
//
// Kept from the original: the pass chain and sizes (mirror pass 800x600,
// blur-outside-screen horizontal + vertical, 128x128 diffused, 12x12
// fullscreen glow), the corner-crease masks that split the bezel into top,
// bottom and sides, the radial / lateral / corner fades, the stochastic
// scatter, the generated bezel and frame shading, and the parameter values.
// Curvature is the default 2D mode (crt-pi barrel); 3D modes, tilt, image
// layers, the glass preset, HDR, the info cache and A/B compare are left out.
// RetroArch runs the game's CRT shader first; here the picture captured from
// the player already has it (the watch view's CRT shader), and this draws it
// curved in the tube. Until a picture arrives the tube stays see-through, so
// the player underneath shows flat.

/** Default Mega Bezel parameters, already in shader units (the slang files
 *  divide the menu values: e.g. HSM_BZL_WIDTH 125 * 0.0008624). */
const P = {
  ASPECT: 4 / 3,                       // TUBE_DIFFUSE_ASPECT (4:3 games)
  BZL_W: 125 * 0.0008624, BZL_H: 100 * 0.0008732,
  FRM_T: 100 * 0.0007,
  BLACK_EDGE: 1.02,                    // tube / picture: a thin black glass edge
};

const A = P.ASPECT;
const FRAME_X = (P.BZL_W / A + 1) * (P.FRM_T / A + 1);   // frame outer size, in tube units
const FRAME_Y = (P.BZL_H + 1) * (P.FRM_T + 1);
const SHADOW = 0.06;                                      // room for the frame's shadow (tube heights)
const CW = FRAME_X + (2 * SHADOW) / A, CH = FRAME_Y + 2 * SHADOW;

/** Layout for the page: the TV box (width / height) and, as fractions of it,
 *  where the tube and the game picture sit. */
export const GEOMETRY = (() => {
  const tube = { w: 1 / CW, h: 1 / CH };
  tube.x = (1 - tube.w) / 2; tube.y = (1 - tube.h) / 2;
  const sw = tube.w / P.BLACK_EDGE, sh = tube.h / P.BLACK_EDGE;
  const screen = { x: (1 - sw) / 2, y: (1 - sh) / 2, w: sw, h: sh };
  return { box: (A * CW) / CH, tube, screen };
})();

const VS = `#version 300 es
in vec2 aPos; out vec2 vUv;
void main() { vUv = aPos * 0.5 + 0.5; gl_Position = vec4(aPos, 0.0, 1.0); }`;

// shared: geometry, and Mega Bezel's helper functions. vUv is y-up (texture
// space); the shader math uses y-down coordinates like RetroArch's vTexCoord.
const COMMON = `#version 300 es
precision highp float;
in vec2 vUv; out vec4 o;
uniform vec2 uTubeOrigin; uniform vec2 uTubeSize; uniform float uBlackEdge;
const float ASPECT = ${A.toFixed(6)};
const float PI = 3.1415;
// smoothstep that, like desktop GLSL / HLSL, also runs "backwards" (edge0 > edge1)
float sstep(float a, float b, float x) { float t = clamp((x - a) / (b - a), 0.0, 1.0); return t * t * (3.0 - 2.0 * t); }
float HHLP_QuadraticBezier(float x, vec2 a) {
  a = clamp(a, 0.0, 1.0);
  if (a.x == 0.5) a += 0.00001;
  float om2a = 1.0 - 2.0 * a.x;
  float t = (sqrt(a.x * a.x + om2a * x) - a.x) / om2a;
  return (1.0 - 2.0 * a.y) * (t * t) + (2.0 * a.y) * t;
}
float HSM_GetCornerMask(vec2 c, float corner_radius, float edge_sharpness) {
  vec2 nc = min(c, vec2(1.0) - c) * vec2(ASPECT, 1.0);
  vec2 cd = vec2(max(corner_radius / 1000.0, (1.0 - edge_sharpness) * 0.01));
  nc = cd - min(nc, cd);
  float d = sqrt(dot(nc, nc));
  return clamp((cd.x - d) * (edge_sharpness * 500.0 + 100.0), 0.0, 1.0);
}
float HHLP_GetDistanceToLine(float x1, float y1, float a, float b, float c) { return abs(a * x1 + b * y1 + c) / sqrt(a * a + b * b); }
vec2 tubeCoord() { return (vec2(vUv.x, 1.0 - vUv.y) - uTubeOrigin) / uTubeSize; }
// curvature mode 2D, default scales: HSM_GetCurvatureValues for a wide screen
const vec2 CURVATURE = vec2(1.0 * 3.0 / 100.0, 2.0 * 1.0 * 2.0 / 100.0);
vec2 HSM_GetCrtPiCurvedCoord(vec2 c, vec2 k) {
  k *= 5.0;
  vec2 barrel = 1.0 - 0.23 * k;
  c -= vec2(0.5);
  float rsq = c.x * c.x + c.y * c.y;
  c += c * (k * rsq);
  c *= barrel;
  return c + vec2(0.5);
}
vec2 HSM_Get2DCurvedCoord(vec2 c) {
  vec2 cc = HSM_GetCrtPiCurvedCoord(c, CURVATURE) - 0.5;
  cc.x *= 0.5 / (HSM_GetCrtPiCurvedCoord(vec2(1.0, 0.5), CURVATURE).x - 0.5);
  cc.y *= 0.5 / (HSM_GetCrtPiCurvedCoord(vec2(0.5, 1.0), CURVATURE).y - 0.5);
  return cc + 0.5;
}
// TUBE_DIFFUSE_COORD (the picture area) from the flat tube coordinate, and
// the curved coordinates of the picture and of the tube (black edge included)
vec2 diffuseCoord(vec2 t) { return (t - 0.5) * uBlackEdge + 0.5; }
vec2 screenCurved(vec2 t) { return HSM_Get2DCurvedCoord(diffuseCoord(t)); }
vec2 tubeCurved(vec2 t) { return (screenCurved(t) - 0.5) / uBlackEdge + 0.5; }
`;

// BR_MirrorLowResPass: the picture, mirrored across its edges to fill the
// whole set, in linear light
const FS_MIRROR = COMMON + `
uniform sampler2D uGame;
vec2 mirrorWrap(vec2 c) { c = mod(c, 2.0); return 1.0 - abs(1.0 - c); }
void main() {
  vec3 c = texture(uGame, mirrorWrap(screenCurved(tubeCoord()))).rgb;
  o = vec4(pow(c, vec3(2.4)), 1.0);
}`;

// blur-outside-screen-horiz / -vert: sharp next to the screen, blurrier
// further out
const FS_BLUR_OUTSIDE = COMMON + `
uniform sampler2D uSrc; uniform sampler2D uMirror; uniform vec2 uStep;
const float HSM_REFLECT_BLUR_NUM_SAMPLES = 12.0, HSM_REFLECT_BLUR_MIN = 0.0, HSM_REFLECT_BLUR_MAX = 0.95, HSM_REFLECT_BLUR_FALLOFF_DISTANCE = 1.0;
void main() {
  vec2 ctr = tubeCurved(tubeCoord()) - 0.5;
  float outermap_range = 0.5 * 2.3 * 0.7;
  vec2 outside_vec = ctr - clamp(ctr, -0.490, 0.490);
  float outside_ratio_warped = clamp(length(outside_vec) / outermap_range, 0.0, 1.0);
  float falloff_distance = 7.0 * HSM_REFLECT_BLUR_FALLOFF_DISTANCE;
  float blur_ratio = clamp(outside_ratio_warped / (falloff_distance / 100.0), 0.0, 1.0);
  blur_ratio = HHLP_QuadraticBezier(clamp(blur_ratio - 0.12, 0.0, 1.0), vec2(0.05, 1.0));
  blur_ratio = HSM_REFLECT_BLUR_MIN + blur_ratio * (HSM_REFLECT_BLUR_MAX - HSM_REFLECT_BLUR_MIN);
  float blur_falloff = (0.5 + 7.0 * sstep(1.0, 0.6, blur_ratio) + 10.0 * sstep(0.6, 0.0, blur_ratio)) / 100.0;
  float blend_with_unblurred = sstep(-0.3, 0.3, HHLP_QuadraticBezier(blur_ratio, vec2(0.5, 0.5)));
  vec3 col = vec3(0.0); float k_total = 0.0;
  for (float i = -HSM_REFLECT_BLUR_NUM_SAMPLES; i <= HSM_REFLECT_BLUR_NUM_SAMPLES; i++) {
    float k = exp(-blur_falloff * i * i);
    k_total += k;
    col += k * texture(uSrc, vUv + uStep * i).rgb;
  }
  o = mix(texture(uMirror, vUv), vec4(col / k_total, 1.0), blend_with_unblurred);
}`;

// every frame: the curved picture in the tube, under the cached bezel layer
const FS_COMPOSITE = COMMON + `
uniform sampler2D uGame; uniform sampler2D uLayer; uniform float uLive;
void main() {
  vec2 t = tubeCoord();
  vec2 sc = screenCurved(t);
  float tube_m = HSM_GetCornerMask((tubeCurved(t) - 0.5) * 1.002 + 0.5, 8.0, 0.99);
  float diffuse_mask = HSM_GetCornerMask((sc - 0.5) * 1.001 + 0.5, 10.0, 0.7);
  vec4 base = uLive > 0.5 ? vec4(texture(uGame, sc).rgb * diffuse_mask, 1.0) * tube_m : vec4(0.0);
  vec4 layer = texture(uLayer, vUv);
  o = layer + base * (1.0 - layer.a);
}`;

// blurs/royale/blur9x9 (the diffused and fullscreen-glow passes)
const FS_BLUR9 = COMMON + `
uniform sampler2D uSrc; uniform vec2 uTexel;
void main() {
  vec3 col = vec3(0.0); float wt = 0.0;
  for (int y = -4; y <= 4; y++) for (int x = -4; x <= 4; x++) {
    float w = exp(-float(x * x + y * y) / 8.0);
    col += w * texture(uSrc, vUv + vec2(x, y) * uTexel).rgb; wt += w;
  }
  o = vec4(col / wt, 1.0);
}`;

// reflection.inc + the generated bezel and frame of bezel-images.inc,
// composited over the game (the page shows the game underneath, so the
// picture area only gets the bezel's shadow)
const FS_FINAL = COMMON + `
uniform sampler2D uBlur; uniform sampler2D uDiffused; uniform sampler2D uGlow;

const float SOURCE_SIZE_Y = 12.0;   // "Source" of the reflection pass is the 12x12 glow pass
// parameters (defaults, in shader units)
const float HSM_GLOBAL_CORNER_RADIUS = 10.0;
const float HSM_BZL_WIDTH = ${P.BZL_W.toFixed(6)}, HSM_BZL_HEIGHT = ${P.BZL_H.toFixed(6)};
const float HSM_BZL_INNER_CORNER_RADIUS_SCALE = 0.8, HSM_BZL_OUTER_CORNER_RADIUS_SCALE = 0.9 * 0.6;
const float HSM_BZL_INNER_EDGE_THICKNESS = 110.0 * 0.00007, HSM_BZL_INNER_EDGE_SHARPNESS = 0.95;
const float HSM_BZL_INNER_EDGE_SHADOW = 0.7, HSM_BZL_NOISE = 0.3;
const float HSM_BZL_BRIGHTNESS = 0.3, HSM_BZL_BRIGHTNESS_MULT_TOP = 0.5, HSM_BZL_BRIGHTNESS_MULT_BOTTOM = 2.0;
const float HSM_BZL_BRIGHTNESS_MULT_SIDES = 1.0, HSM_BZL_BRIGHTNESS_MULT_SIDE_LEFT = 1.0, HSM_BZL_BRIGHTNESS_MULT_SIDE_RIGHT = 1.0;
const float HSM_BZL_HIGHLIGHT = 0.01, HSM_BZL_INNER_EDGE_HIGHLIGHT = 1.0, HSM_BZL_COLOR_VALUE = 0.10;
const float HSM_FRM_THICKNESS = ${P.FRM_T.toFixed(6)}, HSM_FRM_NOISE = 0.3, HSM_FRM_INNER_EDGE_THICKNESS = 100.0 * 0.00003;
const float HSM_FRM_INNER_EDGE_HIGHLIGHT = 14.0 * 0.001, HSM_FRM_OUTER_EDGE_THICKNESS = 100.0 * 0.00006, HSM_FRM_OUTER_EDGE_SHADING = 0.5;
const float HSM_FRM_OUTER_CORNER_RADIUS = 5.0, HSM_FRM_SHADOW_OPACITY = 1.0, HSM_FRM_SHADOW_WIDTH = 0.1;
const float HSM_REFLECT_CORNER_FADE = 0.1, HSM_REFLECT_CORNER_FADE_DISTANCE = 1.0, HSM_REFLECT_CORNER_INNER_SPREAD = 5.0, HSM_REFLECT_CORNER_OUTER_SPREAD = 1.6;
const float HSM_REFLECT_CORNER_SPREAD_FALLOFF = 100.0;
const float HSM_REFLECT_GLOBAL_AMOUNT = 0.4, HSM_REFLECT_GLOBAL_GAMMA_ADJUST = 1.2, HSM_REFLECT_DIRECT_AMOUNT = 1.5, HSM_REFLECT_DIFFUSED_AMOUNT = 0.5;
const float HSM_REFLECT_FULLSCREEN_GLOW = 0.75, HSM_REFLECT_FULLSCREEN_GLOW_GAMMA = 3.0, HSM_REFLECT_BEZEL_INNER_EDGE_AMOUNT = 1.3;
const float HSM_REFLECT_BEZEL_INNER_EDGE_FULLSCREEN_GLOW = 0.4, HSM_REFLECT_FRAME_INNER_EDGE_AMOUNT = 0.5, HSM_REFLECT_FADE_AMOUNT = 1.0;
const float HSM_REFLECT_RADIAL_FADE_WIDTH = 100.0 / 350.0, HSM_REFLECT_RADIAL_FADE_HEIGHT = 100.0 / 350.0;
const float HSM_REFLECT_LATERAL_OUTER_FADE_POSITION = -18.0 / -1000.0, HSM_REFLECT_LATERAL_OUTER_FADE_DISTANCE = 0.2;
const float HSM_REFLECT_NOISE_AMOUNT = 0.5, HSM_REFLECT_NOISE_SAMPLES = 1.0, HSM_REFLECT_NOISE_SAMPLE_DISTANCE = 100.0 / 500.0;

float GetFade(float current_position, float corner_position, float fade_distance) {
  return sstep(corner_position + fade_distance / 2.0, corner_position - fade_distance / 2.0, current_position);
}
float HSM_rand(inout float r) { r = fract(3712.65 * r + 0.61432); return (r - 0.5) * 2.0; }
// HSM_GetStoichaicBlurredSample, 1-sample setting (weights as in the original)
vec4 stoichaic(sampler2D s, vec2 c, float max_blur_size, float blur_ratio) {
  float p = blur_ratio * max_blur_size / SOURCE_SIZE_Y;
  float r = sin(dot(c, vec2(1233.224, 1743.335)));
  vec4 col = vec4(0.0); vec2 rv;
  rv.x = HSM_rand(r); rv.y = HSM_rand(r); col += texture(s, abs(c + rv * p));
  rv.x = HSM_rand(r); rv.y = HSM_rand(r); col += texture(s, abs(c + rv * p)) / 2.0;
  rv.x = HSM_rand(r); rv.y = HSM_rand(r); col += texture(s, abs(c + rv * p)) / 2.0;
  return col;
}
vec3 delin(vec3 c) { return pow(max(c, 0.0), vec3(1.0 / 2.4)); }

void main() {
  vec2 TUBE_FLAT = tubeCoord();
  vec2 TUBE_COORD = tubeCurved(TUBE_FLAT);      // tube_curved_coord
  vec2 tube_ctr = TUBE_COORD - 0.5;
  vec2 TUBE_SCALE = uTubeSize;

  // bezel and frame coordinates (HSM_GetBezelCoords: the outer edge isn't curved)
  vec2 bezel_outer_scale = vec2(HSM_BZL_WIDTH / ASPECT + 1.0, HSM_BZL_HEIGHT + 1.0);
  vec2 BEZEL_COORD = (TUBE_FLAT - 0.5) / bezel_outer_scale + 0.5;
  vec2 FRAME_COORD = (BEZEL_COORD - 0.5) / vec2(HSM_FRM_THICKNESS / ASPECT + 1.0, HSM_FRM_THICKNESS + 1.0) + 0.5;

  float avg_luma = dot(textureLod(uGlow, vec2(0.5), 8.0).rgb, vec3(0.2126, 0.7152, 0.0722));
  float avg_lum_mult = sstep(0.01, 0.5, pow(avg_luma, 1.3));

  float bezel_corner_radius = HSM_BZL_INNER_CORNER_RADIUS_SCALE * HSM_GLOBAL_CORNER_RADIUS;
  vec2 edge_mask_coord = tube_ctr * (1.0 - (HSM_BZL_INNER_EDGE_THICKNESS / vec2(ASPECT, 1.0))) + 0.5;
  float edge_mask = HSM_GetCornerMask(edge_mask_coord, bezel_corner_radius, HSM_BZL_INNER_EDGE_SHARPNESS);
  float outside_tube_mask = 1.0 - HSM_GetCornerMask(tube_ctr * 1.002 + 0.5, bezel_corner_radius, 0.99);
  float TUBE_MASK = 1.0 - outside_tube_mask;
  float OUTSIDE_BEZEL_MASK = 1.0 - HSM_GetCornerMask(BEZEL_COORD, HSM_GLOBAL_CORNER_RADIUS * HSM_BZL_OUTER_CORNER_RADIUS_SCALE, 0.9);

  // outside-of-screen mapping
  float outermap_range = 0.5 * 2.3 * 0.7;
  vec2 outside_vec = (tube_ctr - clamp(tube_ctr, -0.490, 0.490)) * vec2(1.0 / ASPECT, 1.0);
  float outside_ratio_warped = clamp(length(outside_vec) / outermap_range, 0.0, 1.0);
  vec2 corner_ctr_coord = vec2(0.5, -0.5);
  vec2 coord_at_corner = abs(tube_ctr) - vec2(0.5);

  // corner crease: splits the bezel into top / bottom / sides
  vec2 crease_dir = corner_ctr_coord / vec2(HSM_BZL_HEIGHT + 1.0, HSM_BZL_WIDTH + 1.0) - corner_ctr_coord;
  crease_dir *= vec2(ASPECT, 1.0);
  float crease_length = length(crease_dir * (ASPECT > 1.0 ? 0.9 : 1.5));
  float rotation_offset = ASPECT > 1.0 ? 2.0 : 3.0;   // flat screen (curvature mode 0)
  float angle = (atan(crease_dir.y / crease_dir.x) / (2.0 * PI) * 360.0 + rotation_offset) / 360.0 * 2.0 * PI;
  crease_dir = vec2(cos(angle), sin(angle));
  float distance_from_crease = HHLP_GetDistanceToLine(coord_at_corner.x, coord_at_corner.y, 1.0, crease_dir.y / crease_dir.x, 0.0);
  float fade_out_to_corner = HHLP_QuadraticBezier(clamp(length(outside_vec) / (crease_length * 2.0), 0.0, 1.0), vec2(0.5, HSM_REFLECT_CORNER_SPREAD_FALLOFF / 100.0));
  float fade_w_inner = HSM_REFLECT_CORNER_INNER_SPREAD * (TUBE_SCALE.x + TUBE_SCALE.y) * bezel_corner_radius / 10.0 / 250.0 * 1.2;
  float fade_w_outer = HSM_REFLECT_CORNER_OUTER_SPREAD * (TUBE_SCALE.x + TUBE_SCALE.y) * HSM_GLOBAL_CORNER_RADIUS * HSM_BZL_OUTER_CORNER_RADIUS_SCALE / 10.0 / 250.0 * 1.6;
  float corner_fade_width = fade_w_inner + fade_out_to_corner * (fade_w_outer - fade_w_inner);
  vec2 perp = normalize(vec2(crease_dir.y, crease_dir.x));
  vec2 coord_shifted = coord_at_corner - perp * corner_fade_width / 2.0;
  vec2 dir_shifted = crease_dir - perp * corner_fade_width / 2.0;
  float dist_shifted = HHLP_GetDistanceToLine(coord_shifted.x, coord_shifted.y, 1.0, dir_shifted.y / dir_shifted.x, 0.0);
  float top_half_mask = sstep(0.55, 0.5, TUBE_COORD.y);
  float left_half_mask = sstep(0.55, 0.5, TUBE_COORD.x);
  float tb_vs_sides = dot(normalize(coord_shifted), normalize(dir_shifted)) > 0.0 ? 1.0 - sstep(0.0, corner_fade_width / 2.0, dist_shifted) : 1.0;
  float sides_mask = 1.0 - tb_vs_sides;
  float top_mask = top_half_mask * tb_vs_sides;
  float bottom_mask = (1.0 - top_half_mask) * tb_vs_sides;
  float corner_mask = sstep(corner_fade_width / 2.0, 0.0, distance_from_crease);
  float top_corner_mask = corner_mask * top_half_mask;
  float bottom_corner_mask = corner_mask * (1.0 - top_half_mask);

  float frame_inner_edge_mask = 1.0 - HSM_GetCornerMask((BEZEL_COORD - 0.5) * (1.0 + (HSM_FRM_INNER_EDGE_THICKNESS / vec2(ASPECT, 1.0))) + 0.5,
                                                         HSM_GLOBAL_CORNER_RADIUS * HSM_BZL_OUTER_CORNER_RADIUS_SCALE, 0.9);
  float tube_shadow_mask = HSM_GetCornerMask(tube_ctr + 0.5, bezel_corner_radius, 0.0);
  float tube_edge_shadow_mult = HSM_BZL_INNER_EDGE_SHADOW * tube_shadow_mask + (1.0 - HSM_BZL_INNER_EDGE_SHADOW);

  // ---- generated bezel (bezel-images.inc) ----
  vec3 base_color = vec3(pow(HSM_BZL_COLOR_VALUE, 2.4));
  float noise_mask = clamp(fract(sin(dot(tube_ctr + vec2(0.5) + 1.0, vec2(12.9898, 78.233))) * 43758.5453), 0.0, 1.0);
  vec3 base_noise = mix(base_color, 1.5 * base_color * noise_mask, HSM_BZL_NOISE);
  vec3 top_color = HSM_BZL_BRIGHTNESS_MULT_TOP * HSM_BZL_BRIGHTNESS * base_noise;
  vec3 bottom_color = HSM_BZL_BRIGHTNESS_MULT_BOTTOM * HSM_BZL_BRIGHTNESS * base_noise;
  vec3 sides_color = mix(HSM_BZL_BRIGHTNESS_MULT_SIDES * HSM_BZL_BRIGHTNESS_MULT_SIDE_RIGHT * HSM_BZL_BRIGHTNESS * base_noise,
                         HSM_BZL_BRIGHTNESS_MULT_SIDES * HSM_BZL_BRIGHTNESS_MULT_SIDE_LEFT * HSM_BZL_BRIGHTNESS * base_noise, left_half_mask);
  vec3 frame_color = mix(base_color, 1.5 * base_color * noise_mask, 0.6 * HSM_FRM_NOISE);
  vec3 bezel_diffuse = mix(mix(sides_color, top_color, top_mask), bottom_color, bottom_mask);
  float hl_top = 0.2 * top_mask * HHLP_QuadraticBezier(sstep(0.25, 0.0, abs(tube_ctr.x)), vec2(0.5, 0.5));
  float hl_bottom = 0.3 * bottom_mask * HHLP_QuadraticBezier(sstep(0.25, 0.0, abs(tube_ctr.x)), vec2(0.5, 0.5));
  float hl_sides = 0.2 * sides_mask * HHLP_QuadraticBezier(sstep(0.25, 0.0, abs(tube_ctr.y)), vec2(0.5, 0.5));
  float e_top = 0.2 * top_mask * HHLP_QuadraticBezier(sstep(0.8, 0.0, abs(tube_ctr.x)), vec2(0.8, 0.0));
  float e_bottom = 0.3 * bottom_mask * HHLP_QuadraticBezier(sstep(0.8, 0.0, abs(tube_ctr.x)), vec2(0.8, 0.0));
  float e_sides = 0.2 * sides_mask * HHLP_QuadraticBezier(sstep(0.8, 0.0, abs(tube_ctr.y)), vec2(0.8, 0.0));
  float edge_highlight_mask = 0.9 * edge_mask * (e_top + e_bottom + e_sides);
  float combined_highlight = (1.0 + 2.5 * HSM_BZL_NOISE) * (1.0 - noise_mask * 2.5 * HSM_BZL_NOISE) * (hl_top + hl_bottom + hl_sides);
  float highlight_mult = HSM_BZL_HIGHLIGHT * combined_highlight + HSM_BZL_HIGHLIGHT * edge_highlight_mask * HSM_BZL_INNER_EDGE_HIGHLIGHT;
  vec3 bezel_color = bezel_diffuse * (1.0 + 15.0 * highlight_mult) + highlight_mult;
  float fie_mult = HSM_FRM_INNER_EDGE_HIGHLIGHT + HSM_BZL_HIGHLIGHT * 10.0 * HSM_FRM_INNER_EDGE_HIGHLIGHT;
  vec3 frame_inner_edge_color = base_color * (1.0 + 15.0 * fie_mult) + 0.5 * fie_mult;
  bezel_color = mix(bezel_color, frame_inner_edge_color, frame_inner_edge_mask);
  vec2 frame_ctr = FRAME_COORD - 0.5;
  float dist_inside_outer_edge = min(0.5 - abs(frame_ctr.x), 0.5 - abs(frame_ctr.y));
  vec3 frame_diffuse = mix(frame_color, 0.2 * frame_color, HSM_FRM_OUTER_EDGE_SHADING * sstep(HSM_FRM_OUTER_EDGE_THICKNESS, 0.0, dist_inside_outer_edge));
  vec3 bezel_and_frame = mix(bezel_color, frame_diffuse, OUTSIDE_BEZEL_MASK);

  // ---- reflection (reflection.inc) ----
  float fade_corner = sstep(HSM_REFLECT_CORNER_FADE_DISTANCE / 2.0, -HSM_REFLECT_CORNER_FADE_DISTANCE / 2.0, outside_ratio_warped);
  float corner_fade_mask = (top_corner_mask + bottom_corner_mask) * HSM_REFLECT_CORNER_FADE * fade_corner * 2.0 * (1.0 - frame_inner_edge_mask);
  float radial_sides = 1.0 - HHLP_QuadraticBezier(clamp(outside_ratio_warped / HSM_REFLECT_RADIAL_FADE_WIDTH, 0.0, 1.0), vec2(0.0, 1.0));
  float radial_tb = 1.0 - HHLP_QuadraticBezier(clamp(outside_ratio_warped / HSM_REFLECT_RADIAL_FADE_HEIGHT, 0.0, 1.0), vec2(0.0, 1.0));
  float radial_fade_mask = clamp((1.0 - sides_mask) * radial_tb + sides_mask * radial_sides, 0.0, 1.0);
  float radial_inner_fade_mask = clamp(0.3 + 0.7 * HHLP_QuadraticBezier(sstep(0.01, 0.3, outside_ratio_warped / HSM_REFLECT_RADIAL_FADE_WIDTH), vec2(0.1, 0.3)), 0.0, 1.0);
  float distance_ratio = sstep(0.0, 0.075, outside_ratio_warped);
  float lateral_dist = 0.5 * HSM_REFLECT_LATERAL_OUTER_FADE_DISTANCE + distance_ratio * 0.5 * HSM_REFLECT_LATERAL_OUTER_FADE_DISTANCE;
  float lateral_fade_mask = (1.0 - sides_mask) * GetFade(abs(tube_ctr.x) + HSM_REFLECT_LATERAL_OUTER_FADE_POSITION / ASPECT, 0.5, 0.5 * lateral_dist)
                          + sides_mask * GetFade(abs(tube_ctr.y) + HSM_REFLECT_LATERAL_OUTER_FADE_POSITION / ASPECT, 0.5, 0.5 * lateral_dist);
  float final_fade_mask = clamp(HSM_REFLECT_FADE_AMOUNT * radial_fade_mask * lateral_fade_mask, 0.0, 1.0) + 1.0 - HSM_REFLECT_FADE_AMOUNT;
  float blur_max = HHLP_QuadraticBezier(outside_ratio_warped, vec2(0.0, 0.3)) * 3.0;

  vec4 glow_sample = texture(uGlow, vUv);
  vec4 corner_reflection = glow_sample;
  vec4 fullscreen_glow = pow(glow_sample, vec4(HSM_REFLECT_FULLSCREEN_GLOW_GAMMA));
  vec4 diffused = texture(uDiffused, vUv);
  vec4 diffused_blend = mix(diffused, stoichaic(uDiffused, vUv, blur_max, HSM_REFLECT_NOISE_SAMPLE_DISTANCE), HSM_REFLECT_NOISE_AMOUNT);
  vec4 blurred = texture(uBlur, vUv);
  vec4 blurred_blend = mix(blurred, stoichaic(uBlur, vUv, blur_max, HSM_REFLECT_NOISE_SAMPLE_DISTANCE), HSM_REFLECT_NOISE_AMOUNT);
  float lateral_glow = (lateral_fade_mask - 1.0) * 0.8 + 1.0;
  vec4 bezel_reflection = (HSM_REFLECT_DIRECT_AMOUNT * blurred_blend + HSM_REFLECT_DIFFUSED_AMOUNT * diffused_blend) * final_fade_mask;
  bezel_reflection += HSM_REFLECT_CORNER_FADE * 100.0 * corner_reflection * corner_fade_mask;
  bezel_reflection += HSM_REFLECT_FULLSCREEN_GLOW * 1.5 * fullscreen_glow * radial_inner_fade_mask * lateral_glow;
  vec4 edge_reflection = 1.25 * HSM_REFLECT_BEZEL_INNER_EDGE_AMOUNT * (blurred + 0.5 * diffused);
  vec4 reflection = (1.0 - edge_mask) * bezel_reflection + edge_mask * (edge_reflection + clamp(corner_mask, 0.0, 1.0) * corner_reflection);
  reflection = HSM_REFLECT_GLOBAL_AMOUNT * pow(max(reflection, 0.0), vec4(HSM_REFLECT_GLOBAL_GAMMA_ADJUST));
  reflection = clamp(reflection, 0.0, 1.0) * clamp(outside_tube_mask, 0.0, 1.0);
  vec4 edge_glow = HSM_REFLECT_BEZEL_INNER_EDGE_FULLSCREEN_GLOW * edge_highlight_mask * outside_tube_mask
                 * (vec4(0.005) + (avg_lum_mult + 0.5) * (2.0 * fullscreen_glow + vec4(0.01)));
  reflection += clamp(edge_glow, 0.0, 1.0);
  reflection.rgb *= (1.0 - HSM_REFLECT_FRAME_INNER_EDGE_AMOUNT) * (1.0 - frame_inner_edge_mask) + HSM_REFLECT_FRAME_INNER_EDGE_AMOUNT;
  reflection.rgb *= 1.0 - OUTSIDE_BEZEL_MASK;

  // ---- compose (premultiplied; the game shows through the picture area) ----
  float OUTSIDE_FRAME_MASK = 1.0 - HSM_GetCornerMask(frame_ctr + 0.5, HSM_FRM_OUTER_CORNER_RADIUS, 1.0);
  float shadow_outside = 1.0 - HSM_GetCornerMask(frame_ctr * 1.01 + 0.5, HSM_FRM_OUTER_CORNER_RADIUS, 1.0);
  float dist_outside_frame = length(clamp(abs(frame_ctr * 1.01) - 0.495, 0.0, 1.0) * vec2(ASPECT, 1.0));
  float shadow_a = HSM_FRM_SHADOW_OPACITY * shadow_outside * HHLP_QuadraticBezier(sstep(HSM_FRM_SHADOW_WIDTH, 0.0, dist_outside_frame), vec2(1.0, 0.0));
  vec4 outc = vec4(0.0, 0.0, 0.0, clamp(shadow_a, 0.0, 1.0) * OUTSIDE_FRAME_MASK);

  // the tube: the curved picture inside its black glass edge (TUBE_DIFFUSE_MASK),
  // shaded by the bezel; until the picture arrives, see-through with the shadow
  // (the picture goes under this layer in the composite pass)
  vec2 sc = screenCurved(TUBE_FLAT);
  float diffuse_mask = HSM_GetCornerMask((sc - 0.5) * 1.001 + 0.5, HSM_GLOBAL_CORNER_RADIUS, 0.7);
  float tube_a = clamp(TUBE_MASK, 0.0, 1.0) * mix(1.0, 1.0 - tube_edge_shadow_mult, diffuse_mask);
  outc = vec4(0.0, 0.0, 0.0, tube_a) + outc * (1.0 - tube_a);

  float tube_contracted = HSM_GetCornerMask(tube_ctr * 1.004 + 0.5, bezel_corner_radius, 0.99);
  float fb = clamp((1.0 - tube_contracted) * (1.0 - OUTSIDE_FRAME_MASK), 0.0, 1.0);
  vec3 c = delin(bezel_and_frame + reflection.rgb);
  o = vec4(c * fb, fb) + outc * (1.0 - fb);
}`;

/** Sets up the passes on a canvas. Returns null without WebGL2. */
export function createMegaBezel(canvas) {
  const gl = canvas.getContext("webgl2", { alpha: true, premultipliedAlpha: true, antialias: false });
  if (!gl) return null;
  const hdr = !!gl.getExtension("EXT_color_buffer_float");
  const fmt = hdr ? [gl.RGBA16F, gl.RGBA, gl.HALF_FLOAT] : [gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE];
  const G = GEOMETRY;

  function program(fs) {
    const p = gl.createProgram();
    for (const [type, src] of [[gl.VERTEX_SHADER, VS], [gl.FRAGMENT_SHADER, fs]]) {
      const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error("[megabezel] " + gl.getShaderInfoLog(s));
      gl.attachShader(p, s);
    }
    gl.bindAttribLocation(p, 0, "aPos"); gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error("[megabezel] " + gl.getProgramInfoLog(p));
    const u = {}; const n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS);
    for (let i = 0; i < n; i++) { const name = gl.getActiveUniform(p, i).name; u[name] = gl.getUniformLocation(p, name); }
    return { p, u };
  }
  function texture(w, h, mip, data = null, f = fmt) {
    const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texImage2D(gl.TEXTURE_2D, 0, f[0], w, h, 0, f[1], f[2], data);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, mip ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    if (mip) gl.generateMipmap(gl.TEXTURE_2D);
    return t;
  }
  function target(w, h, mip, f = fmt) {
    const tex = texture(w, h, mip, null, f), fbo = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);
    return { tex, fbo, w, h, mip };
  }

  const progs = { mirror: program(FS_MIRROR), blur: program(FS_BLUR_OUTSIDE), blur9: program(FS_BLUR9), final: program(FS_FINAL), composite: program(FS_COMPOSITE) };
  const T = {
    mirror: target(800, 600, false), blurH: target(800, 600, false), blurV: target(800, 600, true),
    diffused: target(128, 128, true), glow: target(12, 12, true),
  };
  const game = texture(1, 1, true, new Uint8Array([0, 0, 0, 255]), [gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE]);
  const vbo = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);

  function pass(prog, out, textures, extra = {}) {
    gl.useProgram(prog.p);
    gl.bindFramebuffer(gl.FRAMEBUFFER, out ? out.fbo : null);
    gl.viewport(0, 0, out ? out.w : canvas.width, out ? out.h : canvas.height);
    gl.uniform2f(prog.u.uTubeOrigin, G.tube.x, G.tube.y);
    gl.uniform2f(prog.u.uTubeSize, G.tube.w, G.tube.h);
    if (prog.u.uBlackEdge) gl.uniform1f(prog.u.uBlackEdge, P.BLACK_EDGE);
    if (prog.u.uLive) gl.uniform1f(prog.u.uLive, live ? 1 : 0);
    Object.entries(textures).forEach(([name, tex], i) => {
      gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, tex); gl.uniform1i(prog.u[name], i);
    });
    for (const [name, v] of Object.entries(extra)) gl.uniform2f(prog.u[name], v[0], v[1]);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    if (out?.mip) { gl.bindTexture(gl.TEXTURE_2D, out.tex); gl.generateMipmap(gl.TEXTURE_2D); }
  }

  let live = false, layer = null;
  return {
    /** Shows a frame. `source` (a video or canvas with the game picture, or
     *  null) is uploaded when given; `full` also redraws the reflections and
     *  bezel (the heavy part, done at a lower rate). */
    render(source, full) {
      if (source) {
        live = true;
        gl.bindTexture(gl.TEXTURE_2D, game);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, source);
        gl.generateMipmap(gl.TEXTURE_2D);
      }
      if (!layer || layer.w !== canvas.width || layer.h !== canvas.height) {
        if (layer) { gl.deleteTexture(layer.tex); gl.deleteFramebuffer(layer.fbo); }
        layer = target(canvas.width, canvas.height, false, [gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE]);
        full = true;
      }
      if (full) this.reflections();
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
      pass(progs.composite, null, { uGame: game, uLayer: layer.tex });
    },
    reflections() {
      pass(progs.mirror, T.mirror, { uGame: game });
      pass(progs.blur, T.blurH, { uSrc: T.mirror.tex, uMirror: T.mirror.tex }, { uStep: [1 / 800, 0] });
      pass(progs.blur, T.blurV, { uSrc: T.blurH.tex, uMirror: T.mirror.tex }, { uStep: [0, 1 / 600] });
      pass(progs.blur9, T.diffused, { uSrc: T.blurV.tex }, { uTexel: [1 / 128, 1 / 128] });
      pass(progs.blur9, T.glow, { uSrc: T.diffused.tex }, { uTexel: [1 / 12, 1 / 12] });
      pass(progs.final, layer, { uBlur: T.blurV.tex, uDiffused: T.diffused.tex, uGlow: T.glow.tex });
    },
    destroy() { gl.getExtension("WEBGL_lose_context")?.loseContext(); },
  };
}
