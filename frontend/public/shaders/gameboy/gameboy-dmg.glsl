/////////////////////////////////////////////////////////////////////////////
// Game Boy dot matrix, single pass                                         //
//                                                                          //
// A one-pass port, for RcadeStation, of Harlequin's "Gameboy Classic       //
// Shader" (libretro glsl-shaders, handheld/gameboy):                       //
//   Copyright (C) 2013 Harlequin : unknown92835@gmail.com                  //
//   Port: Copyright (C) 2026 the RcadeStation contributors                 //
//                                                                          //
// Same look as the original's five passes: dot matrix with one-pixel gaps, //
// pixel opacity from brightness plus a baseline, softened gaps between     //
// dark dots, an offset soft shadow, the paper background texture, the      //
// original palette, and the LCD's slow response (ghosting). Unlike the     //
// original it scales to any window size, not only whole multiples.         //
//                                                                          //
// This program is free software: you can redistribute it and/or modify    //
// it under the terms of the GNU General Public License as published by     //
// the Free Software Foundation, either version 3 of the License, or        //
// (at your option) any later version.                                      //
//                                                                          //
// This program is distributed in the hope that it will be useful,          //
// but WITHOUT ANY WARRANTY; without even the implied warranty of           //
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the            //
// GNU General Public License for more details.                             //
/////////////////////////////////////////////////////////////////////////////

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
uniform sampler2D PrevTexture;
uniform sampler2D Prev1Texture;
uniform sampler2D Prev2Texture;
uniform sampler2D BACKGROUND;
COMPAT_VARYING vec4 TEX0;

// Harlequin's defaults
#define BASELINE_ALPHA  0.10
#define GREY_BALANCE    3.0
#define RESPONSE_TIME   0.333
#define GAP_BLEND       0.1755
#define CONTRAST        0.95
#define SCREEN_LIGHT    1.0
#define PIXEL_OPACITY   1.0
#define BG_SMOOTHING    0.75
#define SHADOW_OPACITY  0.55

// the original palette image: background (left half) and ink (right half)
const vec3 BG_COLOR = vec3(160.0, 170.0, 5.0) / 255.0;
const vec3 FG_COLOR = vec3(29.0, 106.0, 107.0) / 255.0;

// darkness of a game pixel (0 = white, 1 = black), with the LCD's slow response
float darkness(vec2 pixel) {
    vec2 uv = (pixel + 0.5) / TextureSize;
    vec3 c  = abs(1.0 - COMPAT_TEXTURE(Texture, uv).rgb);
    c += (abs(1.0 - COMPAT_TEXTURE(PrevTexture,  uv).rgb) - c) * RESPONSE_TIME;
    c += (abs(1.0 - COMPAT_TEXTURE(Prev1Texture, uv).rgb) - c) * RESPONSE_TIME * RESPONSE_TIME;
    c += (abs(1.0 - COMPAT_TEXTURE(Prev2Texture, uv).rgb) - c) * RESPONSE_TIME * RESPONSE_TIME * RESPONSE_TIME;
    return (c.r + c.g + c.b) / GREY_BALANCE;
}

// opacity of the dot matrix at a position given in game pixels
float dots(vec2 pos, float gap) {
    vec2 p = floor(pos), cell = pos - p;
    float self = darkness(p) + BASELINE_ALPHA;
    bool gx = cell.x < gap, gy = cell.y < gap;      // the gap sits on each dot's left and top edge
    if (!gx && !gy) return self;
    if (gx && gy) return 0.0;
    // a gap between two dots takes a little of both, so dark areas read as solid
    float other = gx ? darkness(p - vec2(1.0, 0.0)) : darkness(p - vec2(0.0, 1.0));
    return GAP_BLEND * (self + other + BASELINE_ALPHA);
}

void main() {
    float scale = OutputSize.y / InputSize.y;       // screen pixels per game pixel
    float gap = 1.0 / scale;                        // one screen pixel
    vec2 pos = TEX0.xy * TextureSize;               // position in game pixels

    float fa = clamp(dots(pos, gap), 0.0, 1.0);

    // soft shadow: the dot matrix one screen pixel down-right, lightly blurred
    vec2 sp = pos - vec2(gap);
    float sa = (dots(sp, gap) * 2.0 + dots(sp + vec2(gap, 0.0), gap) + dots(sp - vec2(gap, 0.0), gap)
              + dots(sp + vec2(0.0, gap), gap) + dots(sp - vec2(0.0, gap), gap)) / 6.0;
    sa = clamp(sa, 0.0, 1.0);

    // paper background, smoothed under the dots, centered on the palette color
    // (screen pixels from the texture coordinate: gl_FragCoord is often half precision in WebGL)
    vec2 px = TEX0.xy * TextureSize / InputSize * OutputSize;
    vec3 paper = COMPAT_TEXTURE(BACKGROUND, fract(px / 1024.0)).rgb;
    if (fa > 0.0) paper -= (paper - 0.5) * BG_SMOOTHING;
    vec3 background = clamp(BG_COLOR + mix(vec3(-1.0), vec3(1.0), paper), 0.0, 1.0);

    // shadows take the ink color as it appears on screen (as in the shader's
    // newer v1.2), which keeps the greens free of the raw palette's blue
    vec3 ink = FG_COLOR * BG_COLOR;
    float shadow = sa * CONTRAST * SHADOW_OPACITY;
    vec3 col = ink * shadow + background * (1.0 - shadow);
    col = ink * fa * CONTRAST + col * (SCREEN_LIGHT - fa * CONTRAST * PIXEL_OPACITY);

    FragColor = vec4(col, 1.0);
}
#endif
