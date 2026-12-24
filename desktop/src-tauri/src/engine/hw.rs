//! Cores that draw with the graphics card (libretro "hardware rendering": Dreamcast and the
//! other 3D systems). The engine's thread gets its own OpenGL context, apart from the
//! game layer's: EGL on Linux (no window needed), WGL on a hidden window on Windows. The
//! core draws each frame into a framebuffer we give it; the finished frame is read back
//! into the same picture the 2D cores make (Frame.rgba), so the game layer, the shaders,
//! screenshots, save-state pictures and translation all work unchanged.

use std::cell::RefCell;
use std::ffi::{c_char, c_uint, c_void, CStr};

pub const HW_FRAME_BUFFER_VALID: usize = usize::MAX;

pub const CONTEXT_NONE: c_uint = 0;
pub const CONTEXT_OPENGL: c_uint = 1;
pub const CONTEXT_OPENGLES2: c_uint = 2;
pub const CONTEXT_OPENGL_CORE: c_uint = 3;
pub const CONTEXT_OPENGLES3: c_uint = 4;

pub type proc_t = Option<unsafe extern "C" fn()>;

#[repr(C)]
#[allow(non_camel_case_types)]
pub struct retro_hw_render_callback {
    pub context_type: c_uint,
    pub context_reset: Option<unsafe extern "C" fn()>,
    pub get_current_framebuffer: Option<unsafe extern "C" fn() -> usize>,
    pub get_proc_address: Option<unsafe extern "C" fn(*const c_char) -> proc_t>,
    pub depth: bool,
    pub stencil: bool,
    pub bottom_left_origin: bool,
    pub version_major: c_uint,
    pub version_minor: c_uint,
    pub cache_context: bool,
    pub context_destroy: Option<unsafe extern "C" fn()>,
    pub debug_context: bool,
}

// the few GL calls the engine itself makes (the core loads its own)
const FRAMEBUFFER: u32 = 0x8D40;
const READ_FRAMEBUFFER: u32 = 0x8CA8;
const READ_FRAMEBUFFER_BINDING: u32 = 0x8CAA;
const RENDERBUFFER: u32 = 0x8D41;
const COLOR_ATTACHMENT0: u32 = 0x8CE0;
const DEPTH_STENCIL_ATTACHMENT: u32 = 0x821A;
const DEPTH_ATTACHMENT: u32 = 0x8D00;
const DEPTH24_STENCIL8: u32 = 0x88F0;
const DEPTH_COMPONENT24: u32 = 0x81A6;
const TEXTURE_2D: u32 = 0x0DE1;
const TEXTURE_BINDING_2D: u32 = 0x8069;
const RGBA8: u32 = 0x8058;
const RGBA: u32 = 0x1908;
const UNSIGNED_BYTE: u32 = 0x1401;
const PACK_ALIGNMENT: u32 = 0x0D05;
const PIXEL_PACK_BUFFER: u32 = 0x88EB;
const PIXEL_PACK_BUFFER_BINDING: u32 = 0x88ED;
const FRAMEBUFFER_COMPLETE: u32 = 0x8CD5;
const VENDOR: u32 = 0x1F00;
const RENDERER: u32 = 0x1F01;
const VERSION: u32 = 0x1F02;

#[allow(non_snake_case)]
struct Gl {
    GenFramebuffers: unsafe extern "system" fn(i32, *mut u32),
    BindFramebuffer: unsafe extern "system" fn(u32, u32),
    FramebufferTexture2D: unsafe extern "system" fn(u32, u32, u32, u32, i32),
    FramebufferRenderbuffer: unsafe extern "system" fn(u32, u32, u32, u32),
    CheckFramebufferStatus: unsafe extern "system" fn(u32) -> u32,
    DeleteFramebuffers: unsafe extern "system" fn(i32, *const u32),
    GenRenderbuffers: unsafe extern "system" fn(i32, *mut u32),
    BindRenderbuffer: unsafe extern "system" fn(u32, u32),
    RenderbufferStorage: unsafe extern "system" fn(u32, u32, i32, i32),
    DeleteRenderbuffers: unsafe extern "system" fn(i32, *const u32),
    GenTextures: unsafe extern "system" fn(i32, *mut u32),
    BindTexture: unsafe extern "system" fn(u32, u32),
    TexImage2D: unsafe extern "system" fn(u32, i32, i32, i32, i32, i32, u32, u32, *const c_void),
    DeleteTextures: unsafe extern "system" fn(i32, *const u32),
    GetIntegerv: unsafe extern "system" fn(u32, *mut i32),
    PixelStorei: unsafe extern "system" fn(u32, i32),
    BindBuffer: unsafe extern "system" fn(u32, u32),
    ReadPixels: unsafe extern "system" fn(i32, i32, i32, i32, u32, u32, *mut c_void),
    GetString: unsafe extern "system" fn(u32) -> *const u8,
    Finish: unsafe extern "system" fn(),
}

impl Gl {
    fn load(get: impl Fn(&CStr) -> *const c_void) -> Result<Gl, String> {
        macro_rules! f {
            ($n:literal) => {{
                let p = get($n);
                if p.is_null() {
                    return Err(format!("OpenGL has no {}", $n.to_string_lossy()));
                }
                unsafe { std::mem::transmute::<*const c_void, _>(p) }
            }};
        }
        Ok(Gl {
            GenFramebuffers: f!(c"glGenFramebuffers"),
            BindFramebuffer: f!(c"glBindFramebuffer"),
            FramebufferTexture2D: f!(c"glFramebufferTexture2D"),
            FramebufferRenderbuffer: f!(c"glFramebufferRenderbuffer"),
            CheckFramebufferStatus: f!(c"glCheckFramebufferStatus"),
            DeleteFramebuffers: f!(c"glDeleteFramebuffers"),
            GenRenderbuffers: f!(c"glGenRenderbuffers"),
            BindRenderbuffer: f!(c"glBindRenderbuffer"),
            RenderbufferStorage: f!(c"glRenderbufferStorage"),
            DeleteRenderbuffers: f!(c"glDeleteRenderbuffers"),
            GenTextures: f!(c"glGenTextures"),
            BindTexture: f!(c"glBindTexture"),
            TexImage2D: f!(c"glTexImage2D"),
            DeleteTextures: f!(c"glDeleteTextures"),
            GetIntegerv: f!(c"glGetIntegerv"),
            PixelStorei: f!(c"glPixelStorei"),
            BindBuffer: f!(c"glBindBuffer"),
            ReadPixels: f!(c"glReadPixels"),
            GetString: f!(c"glGetString"),
            Finish: f!(c"glFinish"),
        })
    }
}

pub struct Hw {
    plat: platform::Context,
    gl: Gl,
    cb: retro_hw_render_callback,
    fbo: u32,
    tex: u32,
    depth: u32,
    size: (u32, u32),
    buf: Vec<u8>,
    reset_done: bool,
    reads: u32,
    read_time: std::time::Duration,
}

/// The picture as 32-bit pixels (RGBA bytes: alpha is the top byte read little-endian).
fn bytemuck_u32(b: &mut [u8]) -> &mut [u32] {
    let n = b.len() / 4;
    // (Vec<u8> from the allocator is at least 8-byte aligned)
    assert_eq!(b.as_ptr() as usize % 4, 0);
    unsafe { std::slice::from_raw_parts_mut(b.as_mut_ptr() as *mut u32, n) }
}

/// Frames read back since last asked, and the time it took.
pub fn take_read_time() -> (u32, std::time::Duration) {
    with_hw(|h| (std::mem::take(&mut h.reads), std::mem::take(&mut h.read_time))).unwrap_or_default()
}

thread_local! {
    static HW: RefCell<Option<Hw>> = const { RefCell::new(None) };
}

fn with_hw<R>(f: impl FnOnce(&mut Hw) -> R) -> Option<R> {
    HW.with(|h| h.borrow_mut().as_mut().map(f))
}

pub fn active() -> bool {
    HW.with(|h| h.borrow().is_some())
}

/// SET_HW_RENDER: make the context the core asks for (current on this thread from now on)
/// and fill in our two calls.
pub unsafe fn set_hw_render(cb: *mut retro_hw_render_callback) -> bool {
    let req = unsafe { &mut *cb };
    let (major, minor) = (req.version_major, req.version_minor);
    let kind = req.context_type;
    if !matches!(kind, CONTEXT_OPENGL | CONTEXT_OPENGL_CORE) {
        crate::config::log(&format!("engine: the core asked for graphics type {kind}, which the app doesn't offer"));
        return false;
    }
    if active() {
        // asked again (some cores ask once per try): the context is here already
        req.get_current_framebuffer = Some(current_framebuffer);
        req.get_proc_address = Some(proc_address);
        with_hw(|h| {
            h.cb = unsafe { std::ptr::read(req) };
        });
        return true;
    }
    let core = kind == CONTEXT_OPENGL_CORE;
    let plat = match platform::Context::new(core, major, minor) {
        Ok(p) => p,
        Err(e) => {
            crate::config::log(&format!("engine: no OpenGL context for the core: {e}"));
            return false;
        }
    };
    let gl = match Gl::load(|n| plat.proc(n)) {
        Ok(g) => g,
        Err(e) => {
            crate::config::log(&format!("engine: {e}"));
            return false;
        }
    };
    unsafe {
        let s = |w| {
            let p = (gl.GetString)(w);
            if p.is_null() { String::new() } else { CStr::from_ptr(p as *const c_char).to_string_lossy().to_string() }
        };
        crate::config::log(&format!(
            "engine: OpenGL {} for the core ({} {}, {})",
            if core { "core" } else { "compatibility" },
            s(VENDOR),
            s(RENDERER),
            s(VERSION)
        ));
    }
    req.get_current_framebuffer = Some(current_framebuffer);
    req.get_proc_address = Some(proc_address);
    let cb = unsafe { std::ptr::read(req) };
    HW.with(|h| *h.borrow_mut() = Some(Hw { plat, gl, cb, fbo: 0, tex: 0, depth: 0, size: (0, 0), buf: vec![], reset_done: false, reads: 0, read_time: std::time::Duration::ZERO }));
    true
}

/// After the game loaded: the framebuffer at the biggest size the core will draw, then the
/// core sets itself up (context_reset).
pub fn start(max_w: u32, max_h: u32) {
    let Some(reset) = with_hw(|h| {
        h.ensure_size(max_w.max(640), max_h.max(480));
        h.reset_done = true;
        h.cb.context_reset
    }) else {
        return;
    };
    if let Some(r) = reset {
        unsafe { r() };
    }
}

/// The core may draw bigger now (SET_SYSTEM_AV_INFO / SET_GEOMETRY).
pub fn grow(max_w: u32, max_h: u32) {
    with_hw(|h| {
        if h.reset_done && (max_w > h.size.0 || max_h > h.size.1) {
            h.ensure_size(max_w.max(h.size.0), max_h.max(h.size.1));
        }
    });
}

/// The game ends: the core lets go of its things, then the context goes.
pub fn stop_before_unload() {
    let destroy = with_hw(|h| h.cb.context_destroy).flatten();
    if let Some(d) = destroy {
        unsafe { d() };
    }
}

pub fn end() {
    HW.with(|h| {
        if let Some(mut hw) = h.borrow_mut().take() {
            hw.free();
            hw.plat.destroy();
        }
    });
}

/// A finished frame (width x height, drawn from the bottom left): into `out`, top row first.
pub fn read_frame(width: u32, height: u32, out: &mut Vec<u8>) -> bool {
    with_hw(|h| h.read(width, height, out)).unwrap_or(false)
}

/// (Windows: the hidden window's messages)
pub fn pump() {
    with_hw(|h| h.plat.pump());
}

impl Hw {
    fn ensure_size(&mut self, w: u32, h: u32) {
        let g = &self.gl;
        unsafe {
            if self.fbo == 0 {
                (g.GenFramebuffers)(1, &mut self.fbo);
                FBO.store(self.fbo, std::sync::atomic::Ordering::SeqCst);
                (g.GenTextures)(1, &mut self.tex);
                if self.cb.depth {
                    (g.GenRenderbuffers)(1, &mut self.depth);
                }
            }
            let mut old_tex = 0;
            (g.GetIntegerv)(TEXTURE_BINDING_2D, &mut old_tex);
            (g.BindTexture)(TEXTURE_2D, self.tex);
            (g.TexImage2D)(TEXTURE_2D, 0, RGBA8 as i32, w as i32, h as i32, 0, RGBA, UNSIGNED_BYTE, std::ptr::null());
            (g.BindTexture)(TEXTURE_2D, old_tex as u32);
            (g.BindFramebuffer)(FRAMEBUFFER, self.fbo);
            (g.FramebufferTexture2D)(FRAMEBUFFER, COLOR_ATTACHMENT0, TEXTURE_2D, self.tex, 0);
            if self.depth != 0 {
                (g.BindRenderbuffer)(RENDERBUFFER, self.depth);
                if self.cb.stencil {
                    (g.RenderbufferStorage)(RENDERBUFFER, DEPTH24_STENCIL8, w as i32, h as i32);
                    (g.FramebufferRenderbuffer)(FRAMEBUFFER, DEPTH_STENCIL_ATTACHMENT, RENDERBUFFER, self.depth);
                } else {
                    (g.RenderbufferStorage)(RENDERBUFFER, DEPTH_COMPONENT24, w as i32, h as i32);
                    (g.FramebufferRenderbuffer)(FRAMEBUFFER, DEPTH_ATTACHMENT, RENDERBUFFER, self.depth);
                }
                (g.BindRenderbuffer)(RENDERBUFFER, 0);
            }
            let st = (g.CheckFramebufferStatus)(FRAMEBUFFER);
            if st != FRAMEBUFFER_COMPLETE {
                crate::config::log(&format!("engine: the core's framebuffer isn't complete ({st:#x})"));
            }
            (g.BindFramebuffer)(FRAMEBUFFER, 0);
        }
        self.size = (w, h);
    }

    fn read(&mut self, w: u32, h: u32, out: &mut Vec<u8>) -> bool {
        if self.fbo == 0 || w == 0 || h == 0 {
            return false;
        }
        let t = std::time::Instant::now();
        let ok = self.read_inner(w, h, out);
        self.reads += 1;
        self.read_time += t.elapsed();
        ok
    }

    fn read_inner(&mut self, w: u32, h: u32, out: &mut Vec<u8>) -> bool {
        let (w, h) = (w.min(self.size.0), h.min(self.size.1));
        let row = w as usize * 4;
        self.buf.resize(row * h as usize, 0);
        let g = &self.gl;
        unsafe {
            let (mut old_read, mut old_pack, mut old_align) = (0, 0, 0);
            (g.GetIntegerv)(READ_FRAMEBUFFER_BINDING, &mut old_read);
            (g.GetIntegerv)(PIXEL_PACK_BUFFER_BINDING, &mut old_pack);
            (g.GetIntegerv)(PACK_ALIGNMENT, &mut old_align);
            (g.BindFramebuffer)(READ_FRAMEBUFFER, self.fbo);
            (g.BindBuffer)(PIXEL_PACK_BUFFER, 0);
            (g.PixelStorei)(PACK_ALIGNMENT, 1);
            (g.ReadPixels)(0, 0, w as i32, h as i32, RGBA, UNSIGNED_BYTE, self.buf.as_mut_ptr() as *mut c_void);
            (g.PixelStorei)(PACK_ALIGNMENT, old_align);
            (g.BindBuffer)(PIXEL_PACK_BUFFER, old_pack as u32);
            (g.BindFramebuffer)(READ_FRAMEBUFFER, old_read as u32);
        }
        out.resize(row * h as usize, 0);
        // (a GL framebuffer is read from the bottom row up; the picture is opaque)
        for (y, o) in out.chunks_exact_mut(row).enumerate() {
            let src = h as usize - 1 - y;
            o.copy_from_slice(&self.buf[src * row..(src + 1) * row]);
        }
        for px in bytemuck_u32(out) {
            *px |= u32::from_ne_bytes([0, 0, 0, 255]);
        }
        true
    }

    fn free(&mut self) {
        let g = &self.gl;
        unsafe {
            if self.fbo != 0 {
                FBO.store(0, std::sync::atomic::Ordering::SeqCst);
                (g.DeleteFramebuffers)(1, &self.fbo);
                (g.DeleteTextures)(1, &self.tex);
            }
            if self.depth != 0 {
                (g.DeleteRenderbuffers)(1, &self.depth);
            }
            (g.Finish)();
        }
    }
}

/// The framebuffer the core draws into, for any thread: some cores ask from a thread of their
/// own (PPSSPP's emulation thread sets its render target there), where `HW`, kept per thread,
/// has nothing, and a 0 sent them drawing into the hidden surface: a black picture.
static FBO: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);

unsafe extern "C" fn current_framebuffer() -> usize {
    FBO.load(std::sync::atomic::Ordering::SeqCst) as usize
}

unsafe extern "C" fn proc_address(name: *const c_char) -> proc_t {
    if name.is_null() {
        return None;
    }
    let n = unsafe { CStr::from_ptr(name) };
    let p = HW.with(|h| h.borrow().as_ref().map(|h| h.plat.proc(n))).unwrap_or(std::ptr::null());
    if p.is_null() { None } else { Some(unsafe { std::mem::transmute::<*const c_void, unsafe extern "C" fn()>(p) }) }
}

#[cfg(target_os = "linux")]
mod platform {
    //! EGL, loaded at run time: a context with no window (Mesa's surfaceless platform,
    //! else the default display with a tiny off-screen surface).
    use std::ffi::{c_void, CStr};

    type Dpy = *mut c_void;
    const EGL_NONE: i32 = 0x3038;
    const EGL_PLATFORM_SURFACELESS_MESA: u32 = 0x31DD;
    const EGL_EXTENSIONS: i32 = 0x3055;
    const EGL_OPENGL_API: u32 = 0x30A2;
    const EGL_SURFACE_TYPE: i32 = 0x3033;
    const EGL_PBUFFER_BIT: i32 = 0x0001;
    const EGL_RENDERABLE_TYPE: i32 = 0x3040;
    const EGL_OPENGL_BIT: i32 = 0x0008;
    const EGL_RED_SIZE: i32 = 0x3024;
    const EGL_GREEN_SIZE: i32 = 0x3023;
    const EGL_BLUE_SIZE: i32 = 0x3022;
    const EGL_WIDTH: i32 = 0x3057;
    const EGL_HEIGHT: i32 = 0x3056;
    const EGL_CONTEXT_MAJOR_VERSION: i32 = 0x3098;
    const EGL_CONTEXT_MINOR_VERSION: i32 = 0x30FB;
    const EGL_CONTEXT_OPENGL_PROFILE_MASK: i32 = 0x30FD;
    const EGL_CORE_BIT: i32 = 1;
    const EGL_COMPAT_BIT: i32 = 2;

    #[allow(non_snake_case)]
    struct Egl {
        _lib: libloading::Library,
        GetProcAddress: unsafe extern "C" fn(*const i8) -> *const c_void,
        QueryString: unsafe extern "C" fn(Dpy, i32) -> *const i8,
        GetDisplay: unsafe extern "C" fn(*mut c_void) -> Dpy,
        Initialize: unsafe extern "C" fn(Dpy, *mut i32, *mut i32) -> u32,
        BindAPI: unsafe extern "C" fn(u32) -> u32,
        ChooseConfig: unsafe extern "C" fn(Dpy, *const i32, *mut *mut c_void, i32, *mut i32) -> u32,
        CreateContext: unsafe extern "C" fn(Dpy, *mut c_void, *mut c_void, *const i32) -> *mut c_void,
        CreatePbufferSurface: unsafe extern "C" fn(Dpy, *mut c_void, *const i32) -> *mut c_void,
        MakeCurrent: unsafe extern "C" fn(Dpy, *mut c_void, *mut c_void, *mut c_void) -> u32,
        DestroyContext: unsafe extern "C" fn(Dpy, *mut c_void) -> u32,
        DestroySurface: unsafe extern "C" fn(Dpy, *mut c_void) -> u32,
        GetError: unsafe extern "C" fn() -> i32,
    }

    pub struct Context {
        egl: Egl,
        dpy: Dpy,
        ctx: *mut c_void,
        surf: *mut c_void,
    }

    impl Context {
        pub fn new(core: bool, major: u32, minor: u32) -> Result<Context, String> {
            let lib = unsafe { libloading::Library::new("libEGL.so.1") }.map_err(|e| format!("no libEGL: {e}"))?;
            macro_rules! f {
                ($n:literal) => {
                    *unsafe { lib.get($n) }.map_err(|e| format!("libEGL: {e}"))?
                };
            }
            let egl = Egl {
                GetProcAddress: f!(b"eglGetProcAddress"),
                QueryString: f!(b"eglQueryString"),
                GetDisplay: f!(b"eglGetDisplay"),
                Initialize: f!(b"eglInitialize"),
                BindAPI: f!(b"eglBindAPI"),
                ChooseConfig: f!(b"eglChooseConfig"),
                CreateContext: f!(b"eglCreateContext"),
                CreatePbufferSurface: f!(b"eglCreatePbufferSurface"),
                MakeCurrent: f!(b"eglMakeCurrent"),
                DestroyContext: f!(b"eglDestroyContext"),
                DestroySurface: f!(b"eglDestroySurface"),
                GetError: f!(b"eglGetError"),
                _lib: lib,
            };
            unsafe {
                let client = (egl.QueryString)(std::ptr::null_mut(), EGL_EXTENSIONS);
                let client = if client.is_null() { String::new() } else { CStr::from_ptr(client).to_string_lossy().to_string() };
                let mut tries: Vec<Dpy> = vec![];
                if client.contains("EGL_MESA_platform_surfaceless") {
                    let gp = (egl.GetProcAddress)(c"eglGetPlatformDisplayEXT".as_ptr());
                    if !gp.is_null() {
                        let gp: unsafe extern "C" fn(u32, *mut c_void, *const i32) -> Dpy = std::mem::transmute(gp);
                        tries.push(gp(EGL_PLATFORM_SURFACELESS_MESA, std::ptr::null_mut(), std::ptr::null()));
                    }
                }
                tries.push((egl.GetDisplay)(std::ptr::null_mut()));
                let mut last = String::from("no EGL display");
                for dpy in tries.into_iter().filter(|d| !d.is_null()) {
                    match Self::on(&egl, dpy, core, major, minor) {
                        Ok((ctx, surf)) => return Ok(Context { egl, dpy, ctx, surf }),
                        Err(e) => last = e,
                    }
                }
                Err(last)
            }
        }

        unsafe fn on(egl: &Egl, dpy: Dpy, core: bool, major: u32, minor: u32) -> Result<(*mut c_void, *mut c_void), String> {
            unsafe {
                let (mut a, mut b) = (0, 0);
                if (egl.Initialize)(dpy, &mut a, &mut b) == 0 {
                    return Err(format!("eglInitialize failed ({:#x})", (egl.GetError)()));
                }
                if (egl.BindAPI)(EGL_OPENGL_API) == 0 {
                    return Err("EGL has no desktop OpenGL".into());
                }
                let attrs = [EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT, EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_NONE];
                let mut cfg = std::ptr::null_mut();
                let mut n = 0;
                (egl.ChooseConfig)(dpy, attrs.as_ptr(), &mut cfg, 1, &mut n);
                let pbuffer = n > 0;
                if !pbuffer {
                    // (no off-screen surfaces: a context needing none)
                    let attrs = [EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT, EGL_NONE];
                    (egl.ChooseConfig)(dpy, attrs.as_ptr(), &mut cfg, 1, &mut n);
                    if n == 0 {
                        return Err("no EGL config for OpenGL".into());
                    }
                }
                // the version asked for, or higher (a driver gives its newest anyway)
                let want = (major.max(if core { 3 } else { 0 }), if major == 0 && core { 2 } else { minor });
                let mut ctx = std::ptr::null_mut();
                for (ma, mi) in [(4, 6), (4, 3), (3, 3), (3, 2), want] {
                    if (ma, mi) < want {
                        continue;
                    }
                    let attrs = if core || ma > 3 || (ma == 3 && mi >= 2) {
                        vec![EGL_CONTEXT_MAJOR_VERSION, ma as i32, EGL_CONTEXT_MINOR_VERSION, mi as i32, EGL_CONTEXT_OPENGL_PROFILE_MASK, if core { EGL_CORE_BIT } else { EGL_COMPAT_BIT }, EGL_NONE]
                    } else {
                        vec![EGL_NONE]
                    };
                    ctx = (egl.CreateContext)(dpy, cfg, std::ptr::null_mut(), attrs.as_ptr());
                    if !ctx.is_null() {
                        break;
                    }
                }
                if ctx.is_null() {
                    return Err(format!("eglCreateContext failed ({:#x})", (egl.GetError)()));
                }
                let surf = if pbuffer {
                    let sa = [EGL_WIDTH, 16, EGL_HEIGHT, 16, EGL_NONE];
                    (egl.CreatePbufferSurface)(dpy, cfg, sa.as_ptr())
                } else {
                    std::ptr::null_mut()
                };
                if (egl.MakeCurrent)(dpy, surf, surf, ctx) == 0 {
                    let e = (egl.GetError)();
                    (egl.DestroyContext)(dpy, ctx);
                    return Err(format!("eglMakeCurrent failed ({e:#x})"));
                }
                Ok((ctx, surf))
            }
        }

        pub fn proc(&self, name: &CStr) -> *const c_void {
            unsafe { (self.egl.GetProcAddress)(name.as_ptr()) }
        }

        pub fn pump(&self) {}

        pub fn destroy(&mut self) {
            unsafe {
                (self.egl.MakeCurrent)(self.dpy, std::ptr::null_mut(), std::ptr::null_mut(), std::ptr::null_mut());
                (self.egl.DestroyContext)(self.dpy, self.ctx);
                if !self.surf.is_null() {
                    (self.egl.DestroySurface)(self.dpy, self.surf);
                }
            }
        }
    }
}

#[cfg(windows)]
mod platform {
    //! WGL on a hidden window of the engine's own.
    use std::ffi::{c_void, CStr};
    use windows::core::{s, w, PCSTR};
    use windows::Win32::Foundation::{HMODULE, HWND, LPARAM, LRESULT, WPARAM};
    use windows::Win32::Graphics::Gdi::{GetDC, ReleaseDC, HDC};
    use windows::Win32::Graphics::OpenGL::*;
    use windows::Win32::System::LibraryLoader::{GetModuleHandleW, GetProcAddress, LoadLibraryW};
    use windows::Win32::UI::WindowsAndMessaging::*;

    const WGL_CONTEXT_MAJOR_VERSION_ARB: i32 = 0x2091;
    const WGL_CONTEXT_MINOR_VERSION_ARB: i32 = 0x2092;
    const WGL_CONTEXT_PROFILE_MASK_ARB: i32 = 0x9126;
    const WGL_CONTEXT_CORE_PROFILE_BIT_ARB: i32 = 1;
    const WGL_CONTEXT_COMPATIBILITY_PROFILE_BIT_ARB: i32 = 2;

    pub struct Context {
        hwnd: HWND,
        dc: HDC,
        ctx: HGLRC,
        opengl32: HMODULE,
    }

    unsafe extern "system" fn wndproc(h: HWND, m: u32, w: WPARAM, l: LPARAM) -> LRESULT {
        unsafe { DefWindowProcW(h, m, w, l) }
    }

    impl Context {
        pub fn new(core: bool, major: u32, minor: u32) -> Result<Context, String> {
            unsafe {
                let e = |x: windows::core::Error| x.to_string();
                let inst = GetModuleHandleW(None).map_err(e)?;
                let class = w!("RcadeEngineGL");
                let wc = WNDCLASSW { lpfnWndProc: Some(wndproc), hInstance: inst.into(), lpszClassName: class, style: CS_OWNDC, ..Default::default() };
                RegisterClassW(&wc); // (again for a later game: "already there" is fine)
                let hwnd = CreateWindowExW(Default::default(), class, w!("RcadeStation engine"), WS_POPUP, 0, 0, 16, 16, None, None, Some(inst.into()), None).map_err(e)?;
                let dc = GetDC(Some(hwnd));
                let pfd = PIXELFORMATDESCRIPTOR {
                    nSize: std::mem::size_of::<PIXELFORMATDESCRIPTOR>() as u16,
                    nVersion: 1,
                    dwFlags: PFD_DRAW_TO_WINDOW | PFD_SUPPORT_OPENGL | PFD_DOUBLEBUFFER,
                    iPixelType: PFD_TYPE_RGBA,
                    cColorBits: 32,
                    cDepthBits: 24,
                    cStencilBits: 8,
                    ..Default::default()
                };
                let pf = ChoosePixelFormat(dc, &pfd);
                if pf == 0 || SetPixelFormat(dc, pf, &pfd).is_err() {
                    return Err("no OpenGL pixel format".into());
                }
                let tmp = wglCreateContext(dc).map_err(e)?;
                wglMakeCurrent(dc, tmp).map_err(e)?;
                let create = wglGetProcAddress(s!("wglCreateContextAttribsARB"));
                let mut ctx = HGLRC::default();
                if let Some(create) = create {
                    let create: unsafe extern "system" fn(HDC, HGLRC, *const i32) -> HGLRC = std::mem::transmute(create);
                    let want = (major.max(if core { 3 } else { 0 }), if major == 0 && core { 2 } else { minor });
                    for (ma, mi) in [(4, 6), (4, 3), (3, 3), (3, 2), want] {
                        if (ma, mi) < want {
                            continue;
                        }
                        let attrs = [
                            WGL_CONTEXT_MAJOR_VERSION_ARB, ma as i32, WGL_CONTEXT_MINOR_VERSION_ARB, mi as i32,
                            WGL_CONTEXT_PROFILE_MASK_ARB, if core { WGL_CONTEXT_CORE_PROFILE_BIT_ARB } else { WGL_CONTEXT_COMPATIBILITY_PROFILE_BIT_ARB },
                            0,
                        ];
                        ctx = create(dc, HGLRC::default(), attrs.as_ptr());
                        if !ctx.is_invalid() {
                            break;
                        }
                    }
                }
                let _ = wglMakeCurrent(HDC::default(), HGLRC::default());
                if ctx.is_invalid() {
                    if core {
                        let _ = wglDeleteContext(tmp);
                        ReleaseDC(Some(hwnd), dc);
                        let _ = DestroyWindow(hwnd);
                        return Err("the driver has no OpenGL 3.2+ core context".into());
                    }
                    ctx = tmp;
                } else {
                    let _ = wglDeleteContext(tmp);
                }
                wglMakeCurrent(dc, ctx).map_err(e)?;
                let opengl32 = LoadLibraryW(w!("opengl32.dll")).map_err(e)?;
                Ok(Context { hwnd, dc, ctx, opengl32 })
            }
        }

        pub fn proc(&self, name: &CStr) -> *const c_void {
            unsafe {
                let p = PCSTR(name.as_ptr() as *const u8);
                match wglGetProcAddress(p) {
                    Some(f) if !matches!(f as usize, 1 | 2 | 3 | usize::MAX) => f as *const c_void,
                    _ => GetProcAddress(self.opengl32, p).map(|f| f as *const c_void).unwrap_or(std::ptr::null()),
                }
            }
        }

        /// (a window nobody answers holds up programs that message every window)
        pub fn pump(&self) {
            unsafe {
                let mut m = MSG::default();
                while PeekMessageW(&mut m, Some(self.hwnd), 0, 0, PM_REMOVE).as_bool() {
                    let _ = TranslateMessage(&m);
                    DispatchMessageW(&m);
                }
            }
        }

        pub fn destroy(&mut self) {
            unsafe {
                let _ = wglMakeCurrent(HDC::default(), HGLRC::default());
                let _ = wglDeleteContext(self.ctx);
                ReleaseDC(Some(self.hwnd), self.dc);
                let _ = DestroyWindow(self.hwnd);
            }
        }
    }
}
