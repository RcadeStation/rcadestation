// "CRT – Hyllian": a one-pass port of libretro's crt-hyllian preset (MIT),
// served from /shaders/crt-hyllian/ with its Sony Wega colour LUT.

export const HYLLIAN_ID = "crt-hyllian.glslp";
const BASE = "/shaders/crt-hyllian/";
const LUT = "Sony_Wega_29FA310_no_gamma-v2.png";
let lut = null;

/** Register the shader with EmulatorJS (it reads shaders once, when it loads). */
export async function registerCrtHyllian() {
  try {
    const [glsl, png] = await Promise.all([
      fetch(BASE + "crt-hyllian.glsl").then((r) => { if (!r.ok) throw new Error("crt-hyllian.glsl"); return r.text(); }),
      fetch(BASE + LUT).then((r) => { if (!r.ok) throw new Error(LUT); return r.arrayBuffer(); }),
    ]);
    lut = new Uint8Array(png);
    window.EJS_shaders = {
      ...(window.EJS_shaders || {}),
      [HYLLIAN_ID]: {
        shader: { type: "text", value: 'shaders = 1\nshader0 = "crt-hyllian.glsl"\nfilter_linear0 = false\n'
          // no scale_type: one pass straight to the screen (see gbShader.js)
          + `textures = "SamplerLUT1"\nSamplerLUT1 = "${LUT}"\nSamplerLUT1_linear = true\n` },
        resources: [{ name: "crt-hyllian.glsl", type: "text", value: glsl }],
      },
    };
  } catch (e) { console.warn("[shaders] CRT – Hyllian unavailable:", e); }
}

/** Put the LUT into the emulator's file system (once the game has started,
 *  before enabling a shader): EmulatorJS corrupts binary shader resources. */
export function writeCrtTextures(FS) {
  if (!lut) return;
  try { FS.mkdir("/shader"); } catch {}
  FS.writeFile(`/shader/${LUT}`, lut);
}
