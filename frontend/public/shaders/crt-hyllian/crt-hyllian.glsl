/*
    Hyllian's CRT Shader: single-pass port for RcadeStation

    Copyright (C) 2011-2024 Hyllian - sergiogdb@gmail.com

    Permission is hereby granted, free of charge, to any person obtaining a copy
    of this software and associated documentation files (the "Software"), to deal
    in the Software without restriction, including without limitation the rights
    to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
    copies of the Software, and to permit persons to whom the Software is
    furnished to do so, subject to the following conditions:

    The above copyright notice and this permission notice shall be included in
    all copies or substantial portions of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
    OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
    THE SOFTWARE.

    This is libretro's slang preset crt/crt-hyllian.slangp with its default
    settings, folded into one pass (multi-pass presets render black in
    EmulatorJS's WebGL build):
      pass 0  multiLUT-linear-fast: Sony Wega 29FA310 color LUT, input gamma 2.4
      pass 1  crt-hyllian-base: Catmull-Rom horizontal filter with anti-ringing,
              Gaussian beam (strength 0.72 - 0.16, width 0.72..1.0), no scanlines
              above 400 lines
      pass 4  blur-glow-mask-geom: output gamma 2.2, aperture-grille mask 1
              (magenta/green) at strength 1, mask gamma 2.4
    Glow (passes 2-3) and curvature are off in the preset, so they are left out.
    Passes 0 and 1 are worked out per source texel, in float, which matches the
    preset's sRGB framebuffers up to rounding.
*/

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
    TEX0.xy = TexCoord.xy * 1.0001;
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
uniform sampler2D SamplerLUT1;
COMPAT_VARYING vec4 TEX0;

// preset defaults
const float INPUT_GAMMA     = 2.4;
const float OUTPUT_GAMMA    = 2.2;
const float BRIGHTBOOST     = 1.0;
const float SCAN_STRENGTH   = 0.72 - 0.16;   // SCANLINES_SHAPE 1 (soft) takes 0.16 off
const float BEAM_MIN_WIDTH  = 0.72;
const float BEAM_MAX_WIDTH  = 1.0;
const float SCAN_CUTOFF     = 400.0;
const float MASK_STRENGTH   = 1.0;
const float MASK_GAMMA      = 2.4;

// horizontal cubic filter, B = 0, C = 0.5 (Catmull-Rom)
const mat4 invX = mat4(-0.5,  1.0, -0.5, 0.0,
                        1.5, -2.5,  0.0, 1.0,
                       -1.5,  2.0,  0.5, 0.0,
                        0.5, -0.5,  0.0, 0.0);

// pass 0: the Sony Wega color LUT (32x32x32, laid out as 32 tiles across)
vec3 grade(vec3 c) {
    float red   = (c.r * 31.0 + 0.4999) / 1024.0;
    float green = (c.g * 31.0 + 0.4999) / 32.0;
    float blue1 = floor(c.b * 31.0) / 32.0 + red;
    float blue2 = ceil(c.b * 31.0) / 32.0 + red;
    float mixer = blue2 > blue1 ? clamp(max((c.b - blue1) / (blue2 - blue1), 0.0), 0.0, 32.0) : 0.0;
    vec3 c1 = COMPAT_TEXTURE(SamplerLUT1, vec2(blue1, green)).rgb;
    vec3 c2 = COMPAT_TEXTURE(SamplerLUT1, vec2(blue2, green)).rgb;
    vec3 o = c1.z < 1.0 ? mix(c1, c2, mixer) : c1;
    return pow(max(o, vec3(0.0)), vec3(INPUT_GAMMA));
}

vec3 src(vec2 uv) { return grade(COMPAT_TEXTURE(Texture, uv).rgb); }

void main() {
    vec2 uv = TEX0.xy;
    vec3 color;

    if (InputSize.y <= SCAN_CUTOFF) {
        // pass 1: the beam
        vec2 pix = uv * TextureSize - vec2(0.5);
        vec2 tc = (floor(pix) + vec2(0.5)) / TextureSize;
        vec2 fp = fract(pix);
        vec2 dx = vec2(1.0 / TextureSize.x, 0.0);
        vec2 dy = vec2(0.0, 1.0 / TextureSize.y);

        vec3 c00 = src(tc - dx);
        vec3 c01 = src(tc);
        vec3 c02 = src(tc + dx);
        vec3 c03 = src(tc + 2.0 * dx);
        vec3 c10 = src(tc - dx + dy);
        vec3 c11 = src(tc + dy);
        vec3 c12 = src(tc + dx + dy);
        vec3 c13 = src(tc + 2.0 * dx + dy);

        vec4 w = vec4(fp.x * fp.x * fp.x, fp.x * fp.x, fp.x, 1.0) * invX;
        vec3 color0 = c00 * w.x + c01 * w.y + c02 * w.z + c03 * w.w;
        vec3 color1 = c10 * w.x + c11 * w.y + c12 * w.z + c13 * w.w;

        // anti-ringing
        color0 = clamp(color0, min(c01, c02), max(c01, c02));
        color1 = clamp(color1, min(c11, c12), max(c11, c12));

        vec3 lum0 = mix(vec3(BEAM_MIN_WIDTH), vec3(BEAM_MAX_WIDTH), color0);
        vec3 lum1 = mix(vec3(BEAM_MIN_WIDTH), vec3(BEAM_MAX_WIDTH), color1);
        vec3 d0 = SCAN_STRENGTH * fp.y / (lum0 * lum0 + 0.0000001);
        vec3 d1 = SCAN_STRENGTH * (1.0 - fp.y) / (lum1 * lum1 + 0.0000001);
        color = color0 * exp(-16.0 * d0 * d0) + color1 * exp(-16.0 * d1 * d1);
    } else {
        color = src(uv);   // high-resolution modes: no scanlines
    }

    // pass 4: gamma and the aperture-grille mask
    color = clamp(BRIGHTBOOST * color, 0.0, 1.0);
    color = pow(color, vec3(1.0 / OUTPUT_GAMMA));
    // (the screen column from the texture coordinate, not gl_FragCoord: that is often half
    // precision in WebGL, whole pixels only up to 2048, so wider screens got a magenta band)
    float col = floor(TEX0.x / 1.0001 * TextureSize.x / InputSize.x * OutputSize.x);
    vec3 mask = mix(vec3(1.0, 0.0, 1.0), vec3(0.0, 1.0, 0.0), mod(col, 2.0));
    color = mask + (1.0 - 2.0 * mask) * pow(abs(mask - color), mask * MASK_STRENGTH * (MASK_GAMMA - 1.0) + 1.0);

    FragColor = vec4(color, 1.0);
}
#endif
