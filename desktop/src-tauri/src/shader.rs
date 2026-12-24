//! RetroArch's GLSL shader presets (.glslp), run the way RetroArch's GL driver
//! runs them, so a shader looks as it does in the browser (where EmulatorJS's
//! RetroArch runs the same files on WebGL 2). Everything runs on OpenGL ES 3.0.
//!
//! A preset is passes of libretro-format GLSL (one file, VERTEX and FRAGMENT
//! halves picked by a #define), each drawing into a framebuffer of its own
//! size or, for the last, into the game's place on the screen. Textures keep
//! the picture's top row at v = 0; only the pass to the screen turns it over.
//! Supported: scale types, linear/nearest, wrap modes, float/sRGB buffers,
//! frame_count_mod, #pragma parameter (and preset overrides), lookup
//! textures (PNG), Orig*, Prev..Prev6, PassPrevN*, and aliases.

use std::collections::HashMap;

/// What the page sends: the preset's text and its files.
#[derive(Clone, Default)]
pub struct Bundle {
    pub preset: String,
    pub files: HashMap<String, Vec<u8>>,
}

#[derive(Clone, Copy, PartialEq, Debug)]
enum ScaleType {
    Source,
    Viewport,
    Absolute,
}

#[derive(Clone, Debug)]
struct PassDesc {
    source: String,
    linear: Option<bool>,
    scale: Option<((ScaleType, f32), (ScaleType, f32))>,
    float_fb: bool,
    srgb_fb: bool,
    wrap: u32,
    frame_count_mod: u64,
    alias: Option<String>,
}

fn wrap_mode(v: &str) -> u32 {
    match v {
        "repeat" => gl::REPEAT,
        "mirrored_repeat" => gl::MIRRORED_REPEAT,
        // (clamp_to_border: GLES 3.0 has none; edge is what WebGL does too)
        _ => gl::CLAMP_TO_EDGE,
    }
}

/// key = value lines (values may be quoted)
fn parse_conf(text: &str) -> HashMap<String, String> {
    let mut out = HashMap::new();
    for line in text.lines() {
        let line = line.split('#').next().unwrap_or("").trim();
        if let Some((k, v)) = line.split_once('=') {
            out.insert(k.trim().to_string(), v.trim().trim_matches('"').to_string());
        }
    }
    out
}

struct Lut {
    name: String,
    tex: u32,
    w: u32,
    h: u32,
}

struct Pass {
    desc: PassDesc,
    prog: u32,
    params: Vec<(i32, f32)>,
    u: HashMap<&'static str, i32>,
    // samplers and sizes looked up by name (Orig, PrevN, PassPrevN, aliases, LUTs)
    named: HashMap<String, (i32, i32, i32)>, // name -> (sampler, TextureSize, InputSize)
    attr_vertex: i32,
    attr_tex: i32,
    attr_color: i32,
    fbo: u32,
    tex: u32,
    size: (u32, u32),
}

pub struct Chain {
    passes: Vec<Pass>,
    luts: Vec<Lut>,
    history: [u32; 8],
    hist_size: [(u32, u32); 8],
    head: usize,
    frames: u64,
    smooth: bool,
    /// quarter turns anticlockwise for the picture on screen (a core's SET_ROTATION)
    pub rotation: u32,
    vbo: u32,
    vao: u32,
}

const VERTS: [f32; 8] = [0.0, 0.0, 1.0, 0.0, 0.0, 1.0, 1.0, 1.0];
const FLIPPED: [f32; 8] = [0.0, 1.0, 1.0, 1.0, 0.0, 0.0, 1.0, 0.0];

/// Texture coordinates of the quad to the screen: turned over for a screen (`flip`: its
/// y runs up, the picture's top row is v = 0), and turned `rot` quarter turns anticlockwise.
/// Worked in the picture's own frame (top row first): a quarter turn anticlockwise shows at
/// (x, y) what was at (1 - y, x).
fn screen_coords(flip: bool, rot: u32) -> [f32; 8] {
    let mut out = [0.0; 8];
    for k in 0..4 {
        let (x, y) = (VERTS[k * 2], VERTS[k * 2 + 1]);
        let (mut sx, mut sy) = (x, if flip { 1.0 - y } else { y });
        for _ in 0..(rot % 4) {
            (sx, sy) = (1.0 - sy, sx);
        }
        out[k * 2] = sx;
        out[k * 2 + 1] = sy;
    }
    out
}

/// The picture as it is, for "no shader" (nearest, or linear with smoothing on).
pub const STOCK: &str = r#"
#if defined(VERTEX)
attribute vec4 VertexCoord;
attribute vec4 TexCoord;
varying vec4 TEX0;
uniform mat4 MVPMatrix;
void main() { gl_Position = MVPMatrix * VertexCoord; TEX0 = TexCoord; }
#elif defined(FRAGMENT)
#ifdef GL_ES
precision mediump float;
#endif
varying vec4 TEX0;
uniform sampler2D Texture;
void main() { gl_FragColor = texture2D(Texture, TEX0.xy); }
#endif
"#;

impl Bundle {
    pub fn stock() -> Bundle {
        let mut files = HashMap::new();
        files.insert("stock.glsl".to_string(), STOCK.as_bytes().to_vec());
        Bundle { preset: "shaders = 1\nshader0 = stock.glsl\n".into(), files }
    }

    fn file(&self, name: &str) -> Option<&Vec<u8>> {
        // presets name files with paths; the page sends them by their last part
        let base = name.rsplit(['/', '\\']).next().unwrap_or(name);
        self.files.get(name).or_else(|| self.files.get(base))
    }
}

unsafe fn compile(stage: u32, src: &str) -> Result<u32, String> {
    unsafe {
        let s = gl::CreateShader(stage);
        let c = std::ffi::CString::new(src).map_err(|e| e.to_string())?;
        gl::ShaderSource(s, 1, &c.as_ptr(), std::ptr::null());
        gl::CompileShader(s);
        let mut ok = 0;
        gl::GetShaderiv(s, gl::COMPILE_STATUS, &mut ok);
        if ok == 0 {
            let mut buf = vec![0u8; 4096];
            let mut n = 0;
            gl::GetShaderInfoLog(s, 4096, &mut n, buf.as_mut_ptr() as *mut _);
            return Err(String::from_utf8_lossy(&buf[..n as usize]).to_string());
        }
        Ok(s)
    }
}

/// RetroArch's way on OpenGL ES (EmulatorJS's WebGL 2): no #version of its own,
/// so GLSL ES 1.00, unless the file names one (taken out and put first); then
/// the stage's #define, then the file.
fn stage_source(src: &str, stage: &str) -> String {
    let mut version = "#version 100".to_string();
    let mut body = String::with_capacity(src.len());
    for line in src.lines() {
        if line.trim_start().starts_with("#version") {
            version = line.trim().to_string();
            body.push('\n'); // (line numbers kept)
        } else {
            body.push_str(line);
            body.push('\n');
        }
    }
    format!("{version}\n#define {stage}\n#define PARAMETER_UNIFORM\n#line 1\n{body}")
}

/// #pragma parameter NAME "Description" default min max step
fn pragma_params(src: &str) -> Vec<(String, f32)> {
    let mut out = vec![];
    for line in src.lines() {
        let l = line.trim();
        if let Some(rest) = l.strip_prefix("#pragma parameter") {
            let rest = rest.trim();
            let name = rest.split_whitespace().next().unwrap_or("").to_string();
            let after = rest.rsplit('"').next().unwrap_or("");
            let def = after.split_whitespace().next().and_then(|v| v.parse().ok()).unwrap_or(0.0);
            if !name.is_empty() && !out.iter().any(|(n, _): &(String, f32)| *n == name) {
                out.push((name, def));
            }
        }
    }
    out
}

unsafe fn texture(w: u32, h: u32, float_fb: bool, srgb: bool) -> u32 {
    unsafe {
        let mut t = 0;
        gl::GenTextures(1, &mut t);
        gl::BindTexture(gl::TEXTURE_2D, t);
        let (ifmt, fmt, ty) = if float_fb {
            (gl::RGBA16F, gl::RGBA, gl::HALF_FLOAT)
        } else if srgb {
            (gl::SRGB8_ALPHA8, gl::RGBA, gl::UNSIGNED_BYTE)
        } else {
            (gl::RGBA8, gl::RGBA, gl::UNSIGNED_BYTE)
        };
        gl::TexImage2D(gl::TEXTURE_2D, 0, ifmt as i32, w.max(1) as i32, h.max(1) as i32, 0, fmt, ty, std::ptr::null());
        t
    }
}

unsafe fn sampling(linear: bool, wrap: u32) {
    unsafe {
        let f = if linear { gl::LINEAR } else { gl::NEAREST } as i32;
        gl::TexParameteri(gl::TEXTURE_2D, gl::TEXTURE_MIN_FILTER, f);
        gl::TexParameteri(gl::TEXTURE_2D, gl::TEXTURE_MAG_FILTER, f);
        gl::TexParameteri(gl::TEXTURE_2D, gl::TEXTURE_WRAP_S, wrap as i32);
        gl::TexParameteri(gl::TEXTURE_2D, gl::TEXTURE_WRAP_T, wrap as i32);
    }
}

fn decode_png(data: &[u8]) -> Result<(u32, u32, Vec<u8>), String> {
    let mut dec = png::Decoder::new(std::io::Cursor::new(data));
    dec.set_transformations(png::Transformations::EXPAND | png::Transformations::ALPHA | png::Transformations::STRIP_16);
    let mut r = dec.read_info().map_err(|e| e.to_string())?;
    let mut buf = vec![0; r.output_buffer_size().ok_or("png too big")?];
    let info = r.next_frame(&mut buf).map_err(|e| e.to_string())?;
    let (w, h) = (info.width, info.height);
    let px = &buf[..info.buffer_size()];
    let rgba = match info.color_type {
        png::ColorType::Rgba => px.to_vec(),
        png::ColorType::GrayscaleAlpha => px.chunks(2).flat_map(|c| [c[0], c[0], c[0], c[1]]).collect(),
        png::ColorType::Rgb => px.chunks(3).flat_map(|c| [c[0], c[1], c[2], 255]).collect(),
        png::ColorType::Grayscale => px.iter().flat_map(|&g| [g, g, g, 255]).collect(),
        _ => return Err("unsupported png".into()),
    };
    Ok((w, h, rgba))
}

const UNIFORMS: [&str; 7] = ["MVPMatrix", "FrameDirection", "FrameCount", "OutputSize", "TextureSize", "InputSize", "Texture"];

impl Chain {
    /// Build a preset's passes (on the GL thread, with its context current).
    pub fn new(b: &Bundle, smooth: bool) -> Result<Chain, String> {
        let conf = parse_conf(&b.preset);
        let n: usize = conf.get("shaders").and_then(|v| v.parse().ok()).ok_or("the preset has no shaders")?;
        let mut descs = vec![];
        for i in 0..n {
            let name = conf.get(&format!("shader{i}")).ok_or(format!("shader{i} missing"))?;
            let source = String::from_utf8_lossy(b.file(name).ok_or(format!("{name} missing"))?).to_string();
            let get = |k: &str| conf.get(&format!("{k}{i}"));
            let st = |v: Option<&String>| match v.map(|s| s.as_str()) {
                Some("viewport") => Some(ScaleType::Viewport),
                Some("absolute") => Some(ScaleType::Absolute),
                Some("source") => Some(ScaleType::Source),
                _ => None,
            };
            let both = st(get("scale_type"));
            let (tx, ty) = (st(get("scale_type_x")).or(both), st(get("scale_type_y")).or(both));
            let num = |k: &str| get(k).and_then(|v| v.parse::<f32>().ok());
            let scale = if tx.is_some() || ty.is_some() {
                let s = num("scale").unwrap_or(1.0);
                Some((
                    (tx.unwrap_or(ScaleType::Source), num("scale_x").unwrap_or(s)),
                    (ty.unwrap_or(ScaleType::Source), num("scale_y").unwrap_or(s)),
                ))
            } else {
                None
            };
            let yes = |k: &str| get(k).map(|v| v == "true" || v == "1");
            descs.push(PassDesc {
                source,
                linear: yes("filter_linear"),
                scale,
                float_fb: yes("float_framebuffer").unwrap_or(false),
                srgb_fb: yes("srgb_framebuffer").unwrap_or(false),
                wrap: wrap_mode(get("wrap_mode").map(|s| s.as_str()).unwrap_or("")),
                frame_count_mod: get("frame_count_mod").and_then(|v| v.parse().ok()).unwrap_or(0),
                alias: get("alias").cloned().filter(|s| !s.is_empty()),
            });
        }
        // parameter values the preset sets
        let overrides: HashMap<String, f32> = conf
            .get("parameters")
            .map(|p| p.split(';').filter_map(|k| Some((k.trim().to_string(), conf.get(k.trim())?.parse().ok()?))).collect())
            .unwrap_or_default();

        unsafe {
            let mut c = Chain { passes: vec![], luts: vec![], history: [0; 8], hist_size: [(0, 0); 8], head: 0, frames: 0, smooth, rotation: 0, vbo: 0, vao: 0 };
            gl::GenVertexArrays(1, &mut c.vao);
            gl::GenBuffers(1, &mut c.vbo);
            for t in c.history.iter_mut() {
                *t = texture(1, 1, false, false);
            }
            // lookup textures
            if let Some(list) = conf.get("textures") {
                for name in list.split(';').map(|s| s.trim()).filter(|s| !s.is_empty()) {
                    let Some(path) = conf.get(name) else { continue };
                    let data = b.file(path).ok_or(format!("{path} missing"))?;
                    let (w, h, rgba) = decode_png(data).map_err(|e| format!("{path}: {e}"))?;
                    let tex = texture(w, h, false, false);
                    gl::TexSubImage2D(gl::TEXTURE_2D, 0, 0, 0, w as i32, h as i32, gl::RGBA, gl::UNSIGNED_BYTE, rgba.as_ptr() as *const _);
                    let linear = conf.get(&format!("{name}_linear")).map(|v| v == "true" || v == "1").unwrap_or(false);
                    let wrap = wrap_mode(conf.get(&format!("{name}_wrap_mode")).map(|s| s.as_str()).unwrap_or(""));
                    sampling(linear, wrap);
                    c.luts.push(Lut { name: name.to_string(), tex, w, h });
                }
            }
            for (i, d) in descs.into_iter().enumerate() {
                // GLSL ES 1.00; a desktop context without ES 2 compatibility gets them as GLSL 1.10
                // (RetroArch's desktop GL driver: same files, no #version)
                let both = |strip: bool| -> Result<(u32, u32), String> {
                    let v = |t: &str| {
                        let s = stage_source(&d.source, t);
                        if strip { s.replacen("#version 100\n", "\n", 1) } else { s }
                    };
                    let vs = compile(gl::VERTEX_SHADER, &v("VERTEX")).map_err(|e| format!("pass {i} vertex: {e}"))?;
                    let fs = compile(gl::FRAGMENT_SHADER, &v("FRAGMENT")).map_err(|e| format!("pass {i} fragment: {e}"))?;
                    Ok((vs, fs))
                };
                let (vs, fs) = match both(false) {
                    Ok(x) => x,
                    Err(e) if d.source.contains("#version") => return Err(e),
                    Err(e) => both(true).map_err(|e2| format!("{e} / {e2}"))?,
                };
                let prog = gl::CreateProgram();
                gl::AttachShader(prog, vs);
                gl::AttachShader(prog, fs);
                gl::LinkProgram(prog);
                gl::DeleteShader(vs);
                gl::DeleteShader(fs);
                let mut ok = 0;
                gl::GetProgramiv(prog, gl::LINK_STATUS, &mut ok);
                if ok == 0 {
                    let mut buf = vec![0u8; 4096];
                    let mut n = 0;
                    gl::GetProgramInfoLog(prog, 4096, &mut n, buf.as_mut_ptr() as *mut _);
                    return Err(format!("pass {i} link: {}", String::from_utf8_lossy(&buf[..n as usize])));
                }
                let loc = |name: &str| {
                    let c = std::ffi::CString::new(name).unwrap();
                    gl::GetUniformLocation(prog, c.as_ptr())
                };
                let attr = |name: &str| {
                    let c = std::ffi::CString::new(name).unwrap();
                    gl::GetAttribLocation(prog, c.as_ptr())
                };
                let u = UNIFORMS.iter().map(|n| (*n, loc(n))).collect();
                let params = pragma_params(&d.source)
                    .into_iter()
                    .map(|(n, def)| (loc(&n), *overrides.get(&n).unwrap_or(&def)))
                    .filter(|(l, _)| *l >= 0)
                    .collect();
                // inputs other than this pass's own, by name
                let mut named = HashMap::new();
                let mut want = |key: String, base: &str| {
                    let s = loc(&format!("{base}Texture"));
                    let ts = loc(&format!("{base}TextureSize"));
                    let is = loc(&format!("{base}InputSize"));
                    if s >= 0 || ts >= 0 || is >= 0 {
                        named.insert(key, (s, ts, is));
                    }
                };
                want("Orig".into(), "Orig");
                want("Prev0".into(), "Prev");
                for k in 1..7 {
                    want(format!("Prev{k}"), &format!("Prev{k}"));
                }
                for k in 0..i {
                    want(format!("Pass{k}"), &format!("Pass{}", k + 1));
                    want(format!("Pass{k}"), &format!("PassPrev{}", i - k));
                }
                for l in &c.luts {
                    let s = loc(&l.name);
                    if s >= 0 {
                        named.insert(format!("Lut:{}", l.name), (s, loc(&format!("{}Size", l.name)), -1));
                    }
                }
                for (k, p) in c.passes.iter().enumerate() {
                    if let Some(a) = &p.desc.alias {
                        let s = loc(a);
                        let ts = loc(&format!("{a}Size"));
                        if s >= 0 || ts >= 0 {
                            named.insert(format!("Pass{k}"), (s, ts, -1));
                        }
                    }
                }
                let mut fbo = 0;
                gl::GenFramebuffers(1, &mut fbo);
                c.passes.push(Pass {
                    desc: d,
                    prog,
                    params,
                    u,
                    named,
                    attr_vertex: attr("VertexCoord"),
                    attr_tex: attr("TexCoord"),
                    attr_color: attr("COLOR"),
                    fbo,
                    tex: 0,
                    size: (0, 0),
                });
            }
            Ok(c)
        }
    }

    /// A new game frame (RGBA, top row first).
    pub fn upload(&mut self, w: u32, h: u32, rgba: &[u8]) {
        self.head = (self.head + 1) % 8;
        self.frames += 1;
        let t = self.history[self.head];
        unsafe {
            gl::BindTexture(gl::TEXTURE_2D, t);
            gl::PixelStorei(gl::UNPACK_ALIGNMENT, 1);
            if self.hist_size[self.head] != (w, h) {
                gl::TexImage2D(gl::TEXTURE_2D, 0, gl::RGBA8 as i32, w as i32, h as i32, 0, gl::RGBA, gl::UNSIGNED_BYTE, rgba.as_ptr() as *const _);
                self.hist_size[self.head] = (w, h);
            } else {
                gl::TexSubImage2D(gl::TEXTURE_2D, 0, 0, 0, w as i32, h as i32, gl::RGBA, gl::UNSIGNED_BYTE, rgba.as_ptr() as *const _);
            }
        }
    }

    /// Draw the newest frame through every pass, the last into `vp` (x, y from
    /// the bottom left, w, h) of the framebuffer `target`. `flip`: turn the
    /// picture over for it (a screen: yes; a Direct3D texture, read top row
    /// first: no).
    pub fn render(&mut self, vp: [i32; 4], target: u32, flip: bool) {
        let (ow, oh) = self.hist_size[self.head];
        if ow == 0 {
            return;
        }
        let n = self.passes.len();
        let mut input = (self.history[self.head], (ow, oh));
        let mut outputs: Vec<(u32, (u32, u32))> = vec![];
        let last_direct = self.passes.last().map(|p| p.desc.scale.is_none()).unwrap_or(true);
        unsafe {
            gl::Disable(gl::BLEND);
            gl::Disable(gl::SCISSOR_TEST);
            gl::Disable(gl::DEPTH_TEST);
            gl::BindVertexArray(self.vao);
            gl::BindBuffer(gl::ARRAY_BUFFER, self.vbo);
            for i in 0..n {
                let to_screen = i == n - 1 && last_direct;
                // this pass's size
                let size = if to_screen {
                    (vp[2].max(1) as u32, vp[3].max(1) as u32)
                } else {
                    let (sx, sy) = self.passes[i].desc.scale.unwrap_or(((ScaleType::Source, 1.0), (ScaleType::Source, 1.0)));
                    let dim = |(t, s): (ScaleType, f32), src: u32, view: i32| -> u32 {
                        (match t {
                            ScaleType::Source => src as f32 * s,
                            ScaleType::Viewport => view as f32 * s,
                            ScaleType::Absolute => s,
                        })
                        .round()
                        .max(1.0) as u32
                    };
                    (dim(sx, input.1 .0, vp[2]), dim(sy, input.1 .1, vp[3]))
                };
                let p = &mut self.passes[i];
                if to_screen {
                    gl::BindFramebuffer(gl::FRAMEBUFFER, target);
                    gl::Viewport(vp[0], vp[1], vp[2], vp[3]);
                } else {
                    if p.size != size || p.tex == 0 {
                        if p.tex != 0 {
                            gl::DeleteTextures(1, &p.tex);
                        }
                        p.tex = texture(size.0, size.1, p.desc.float_fb, p.desc.srgb_fb);
                        sampling(false, gl::CLAMP_TO_EDGE);
                        gl::BindFramebuffer(gl::FRAMEBUFFER, p.fbo);
                        gl::FramebufferTexture2D(gl::FRAMEBUFFER, gl::COLOR_ATTACHMENT0, gl::TEXTURE_2D, p.tex, 0);
                        p.size = size;
                    }
                    gl::BindFramebuffer(gl::FRAMEBUFFER, p.fbo);
                    gl::Viewport(0, 0, size.0 as i32, size.1 as i32);
                    gl::ClearColor(0.0, 0.0, 0.0, 1.0);
                    gl::Clear(gl::COLOR_BUFFER_BIT);
                }
                gl::UseProgram(p.prog);
                // the input, sampled as this pass asks
                gl::ActiveTexture(gl::TEXTURE0);
                gl::BindTexture(gl::TEXTURE_2D, input.0);
                sampling(p.desc.linear.unwrap_or(self.smooth), p.desc.wrap);
                let u = |k: &str| p.u[k];
                gl::Uniform1i(u("Texture"), 0);
                let mvp: [f32; 16] = [2.0, 0.0, 0.0, 0.0, 0.0, 2.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0, -1.0, -1.0, 0.0, 1.0];
                gl::UniformMatrix4fv(u("MVPMatrix"), 1, gl::FALSE, mvp.as_ptr());
                gl::Uniform1i(u("FrameDirection"), 1);
                let fc = if p.desc.frame_count_mod > 0 { self.frames % p.desc.frame_count_mod } else { self.frames };
                gl::Uniform1i(u("FrameCount"), fc as i32);
                gl::Uniform2f(u("OutputSize"), size.0 as f32, size.1 as f32);
                gl::Uniform2f(u("TextureSize"), input.1 .0 as f32, input.1 .1 as f32);
                gl::Uniform2f(u("InputSize"), input.1 .0 as f32, input.1 .1 as f32);
                for (l, v) in &p.params {
                    gl::Uniform1f(*l, *v);
                }
                // other inputs: the original frame, earlier frames, earlier passes, lookup textures
                let mut unit = 1;
                for (key, (s, ts, is)) in &p.named {
                    let (tex, (w, h)) = if key == "Orig" {
                        (self.history[self.head], (ow, oh))
                    } else if let Some(k) = key.strip_prefix("Prev") {
                        let back = k.parse::<usize>().unwrap_or(0) + 1;
                        let idx = (self.head + 8 - back) % 8;
                        (self.history[idx], self.hist_size[idx])
                    } else if let Some(k) = key.strip_prefix("Pass") {
                        match outputs.get(k.parse::<usize>().unwrap_or(usize::MAX)) {
                            Some(o) => *o,
                            None => continue,
                        }
                    } else if let Some(name) = key.strip_prefix("Lut:") {
                        match self.luts.iter().find(|l| l.name == name) {
                            Some(l) => (l.tex, (l.w, l.h)),
                            None => continue,
                        }
                    } else {
                        continue;
                    };
                    if *s >= 0 {
                        gl::ActiveTexture(gl::TEXTURE0 + unit);
                        gl::BindTexture(gl::TEXTURE_2D, tex);
                        if !key.starts_with("Lut:") {
                            sampling(p.desc.linear.unwrap_or(self.smooth), p.desc.wrap);
                        }
                        gl::Uniform1i(*s, unit as i32);
                        unit += 1;
                    }
                    if *ts >= 0 {
                        gl::Uniform2f(*ts, w as f32, h as f32);
                    }
                    if *is >= 0 {
                        gl::Uniform2f(*is, w as f32, h as f32);
                    }
                }
                gl::ActiveTexture(gl::TEXTURE0);
                // the quad: positions, texture coordinates (turned over to the screen), white
                let tc = if to_screen { screen_coords(flip, self.rotation) } else { VERTS };
                let mut data: Vec<f32> = Vec::with_capacity(48);
                for k in 0..4 {
                    data.extend_from_slice(&[VERTS[k * 2], VERTS[k * 2 + 1], 0.0, 1.0]);
                }
                for k in 0..4 {
                    data.extend_from_slice(&[tc[k * 2], tc[k * 2 + 1], 0.0, 1.0]);
                }
                data.extend_from_slice(&[1.0; 16]);
                gl::BufferData(gl::ARRAY_BUFFER, (data.len() * 4) as isize, data.as_ptr() as *const _, gl::STREAM_DRAW);
                for (a, off) in [(p.attr_vertex, 0), (p.attr_tex, 16), (p.attr_color, 32)] {
                    if a >= 0 {
                        gl::EnableVertexAttribArray(a as u32);
                        gl::VertexAttribPointer(a as u32, 4, gl::FLOAT, gl::FALSE, 0, (off * 4) as *const _);
                    }
                }
                gl::DrawArrays(gl::TRIANGLE_STRIP, 0, 4);
                for a in [p.attr_vertex, p.attr_tex, p.attr_color] {
                    if a >= 0 {
                        gl::DisableVertexAttribArray(a as u32);
                    }
                }
                if !to_screen {
                    input = (p.tex, size);
                    outputs.push(input);
                }
            }
            // a last pass with its own size: stretched to the screen as it is
            if !last_direct {
                self.present(input, vp, target, flip);
            }
            gl::BindVertexArray(0);
            gl::UseProgram(0);
        }
    }

    /// The last pass's own-size picture, stretched into the viewport.
    unsafe fn present(&mut self, input: (u32, (u32, u32)), vp: [i32; 4], target: u32, flip: bool) {
        thread_local! { static STOCK_PASS: std::cell::RefCell<Option<Chain>> = const { std::cell::RefCell::new(None) }; }
        let smooth = self.smooth;
        STOCK_PASS.with(|s| {
            let mut s = s.borrow_mut();
            if s.is_none() {
                *s = Chain::new(&Bundle::stock(), smooth).ok();
            }
            if let Some(st) = s.as_mut() {
                st.smooth = smooth;
                st.rotation = self.rotation;
                // (borrow the texture as its frame)
                st.history[st.head] = input.0;
                st.hist_size[st.head] = input.1;
                st.render(vp, target, flip);
            }
        });
    }
}

impl Drop for Chain {
    fn drop(&mut self) {
        unsafe {
            for p in &self.passes {
                gl::DeleteProgram(p.prog);
                gl::DeleteFramebuffers(1, &p.fbo);
                if p.tex != 0 {
                    gl::DeleteTextures(1, &p.tex);
                }
            }
            for l in &self.luts {
                gl::DeleteTextures(1, &l.tex);
            }
            gl::DeleteTextures(8, self.history.as_ptr());
            gl::DeleteBuffers(1, &self.vbo);
            gl::DeleteVertexArrays(1, &self.vao);
        }
    }
}
