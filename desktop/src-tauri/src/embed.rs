//! The game drawn inside the RcadeStation window, under the web page.
//!
//! Linux: the window's WebKitWebView is moved into a GtkOverlay above a
//! GtkGLArea. The GLArea shows the game; the web page (its background
//! transparent) draws the player's menus and popups on top, as in a browser.
//!
//! For now (test build) the GLArea draws a moving test picture and counts its
//! frames, to check the layering, the transparency and the frame rate.

#[cfg(target_os = "linux")]
pub mod linux {
    use gtk::prelude::*;
    use std::cell::Cell;
    use std::rc::Rc;
    use std::time::Instant;

    /// A GL function, from the system's GL dispatch library (libglvnd), for
    /// whichever context GTK made current (EGL or GLX).
    fn gl_symbol(name: &str) -> *const std::ffi::c_void {
        use std::sync::OnceLock;
        static LIB: OnceLock<usize> = OnceLock::new();
        let lib = *LIB.get_or_init(|| unsafe {
            for n in [&b"libOpenGL.so.0\0"[..], &b"libGL.so.1\0"[..]] {
                let h = libc::dlopen(n.as_ptr() as *const _, libc::RTLD_NOW | libc::RTLD_GLOBAL);
                if !h.is_null() {
                    return h as usize;
                }
            }
            0
        });
        if lib == 0 {
            return std::ptr::null();
        }
        let c = std::ffi::CString::new(name).unwrap();
        unsafe { libc::dlsym(lib as *mut _, c.as_ptr()) as *const _ }
    }

    /// Put a GLArea under the window's web view. `snapshot`: write a PNG of the
    /// whole window there after a few seconds (for automated checks).
    /// `source` gives the game being played, if any; without one the layer
    /// draws the test picture (`test`) or nothing.
    pub fn attach(
        web: webkit2gtk::WebView,
        snapshot: Option<String>,
        source: Rc<dyn Fn() -> Option<std::sync::Arc<crate::engine::Shared>>>,
        test: bool,
    ) {
        use webkit2gtk::WebViewExt;
        let Some(parent) = web.parent() else {
            eprintln!("embed: the web view has no parent");
            return;
        };
        let Ok(container) = parent.downcast::<gtk::Box>() else {
            eprintln!("embed: the web view's parent isn't a GtkBox");
            return;
        };
        container.remove(&web);

        let overlay = gtk::Overlay::new();
        let area = gtk::GLArea::new();
        area.set_has_alpha(false);
        area.set_auto_render(false);
        // OpenGL ES 3.0: what WebGL 2 is, so the browser's shaders run the same
        area.set_use_es(true);
        overlay.add(&area);
        overlay.add_overlay(&web);
        container.pack_start(&overlay, true, true, 0);
        web.set_background_color(&gdk::RGBA::new(0.0, 0.0, 0.0, 0.0));

        let source2 = source.clone();
        let gfx: Rc<std::cell::RefCell<Option<Gfx>>> = Rc::new(std::cell::RefCell::new(None));
        let g2 = gfx.clone();
        area.connect_realize(move |a| {
            a.make_current();
            if let Some(e) = a.error() {
                eprintln!("embed: GL context error: {e}");
                return;
            }
            gl::load_with(gl_symbol);
            let es = a.context().map(|c| c.uses_es()).unwrap_or(false);
            match Gfx::new(es) {
                Ok(g) => *g2.borrow_mut() = Some(g),
                Err(e) => eprintln!("embed: GL setup failed: {e}"),
            }
            eprintln!("embed: GL ready (ES: {es})");
        });

        let start = Instant::now();
        let frames = Rc::new(Cell::new(0u64));
        let last_report = Rc::new(Cell::new(Instant::now()));
        let f2 = frames.clone();
        area.connect_render(move |a, _ctx| {
            let t = start.elapsed().as_secs_f32();
            let (w, h) = (a.allocated_width() * a.scale_factor(), a.allocated_height() * a.scale_factor());
            match (source(), gfx.borrow_mut().as_mut()) {
                (Some(src), Some(g)) => g.draw_game(&src, w, h),
                _ if test => test_pattern(t, w, h),
                _ => unsafe {
                    gl::ClearColor(0.0, 0.0, 0.0, 1.0);
                    gl::Clear(gl::COLOR_BUFFER_BIT);
                },
            }
            f2.set(f2.get() + 1);
            gtk::glib::Propagation::Stop
        });

        // one frame per display refresh while a game runs (and nothing to do otherwise)
        let src2 = source2;
        let was = Cell::new(false);
        area.add_tick_callback(move |a, _clock| {
            let live = test || src2().map(|g| g.running.load(std::sync::atomic::Ordering::Relaxed)).unwrap_or(false);
            if live || was.get() {
                a.queue_render();
            }
            was.set(live);
            if last_report.get().elapsed().as_secs_f32() >= 2.0 {
                let n = frames.replace(0);
                let s = last_report.get().elapsed().as_secs_f32();
                eprintln!("embed: {:.1} frames/s", n as f32 / s);
                last_report.set(Instant::now());
            }
            gtk::glib::ControlFlow::Continue
        });

        overlay.show_all();

        if let Some(path) = snapshot {
            let ov = overlay.clone();
            // (debug) a picture every 5 s: <path>-1.png, -2.png...
            let n = Cell::new(0);
            gtk::glib::timeout_add_seconds_local(5, move || {
                n.set(n.get() + 1);
                let path = format!("{}-{}.png", path.trim_end_matches(".png"), n.get());
                let (w, h) = (ov.allocated_width(), ov.allocated_height());
                match cairo::ImageSurface::create(cairo::Format::ARgb32, w, h) {
                    Ok(surf) => {
                        if let Ok(cr) = cairo::Context::new(&surf) {
                            ov.draw(&cr);
                        }
                        let ok = std::fs::File::create(&path).map(|mut f| surf.write_to_png(&mut f).is_ok());
                        eprintln!("embed: snapshot {w}x{h} -> {path} ({ok:?})");
                    }
                    Err(e) => eprintln!("embed: snapshot failed: {e}"),
                }
                if n.get() >= 12 { gtk::glib::ControlFlow::Break } else { gtk::glib::ControlFlow::Continue }
            });
        }
    }

    fn test_pattern(t: f32, w: i32, h: i32) {
        unsafe {
            gl::Disable(gl::SCISSOR_TEST);
            gl::ClearColor(0.10 + 0.08 * (t * 0.7).sin(), 0.05, 0.25 + 0.1 * (t * 0.5).cos(), 1.0);
            gl::Clear(gl::COLOR_BUFFER_BIT);
            gl::Enable(gl::SCISSOR_TEST);
            let size = (h / 5).max(20);
            let (mut x, mut y) = (((w - size) as f32 * (0.5 + 0.5 * (t * 1.3).sin())) as i32, ((h - size) as f32 * (0.5 + 0.4 * (t * 0.9).cos())) as i32);
            if std::env::var_os("RCADE_SPIKE_CENTER").is_some() {
                (x, y) = ((w - size) / 2 + size / 2, (h - size) / 2);
            }
            gl::Scissor(x, y, size, size);
            gl::ClearColor(1.0, 0.75, 0.1, 1.0);
            gl::Clear(gl::COLOR_BUFFER_BIT);
            gl::Disable(gl::SCISSOR_TEST);
        }
    }

    /// What draws the game: one texture, one quad.
    struct Gfx {
        prog: u32,
        vao: u32,
        tex: u32,
        seq: u64,
        tw: u32,
        th: u32,
        aspect: f32,
        chain: Option<crate::shader::Chain>,
        shader_seq: u64,
        /// the glow beside the picture (engine/glow.rs), stretched under the game
        glow_tex: u32,
        glow_seq: u64,
    }

    fn compile(kind: u32, src: &str) -> Result<u32, String> {
        unsafe {
            let sh = gl::CreateShader(kind);
            let c = std::ffi::CString::new(src).unwrap();
            gl::ShaderSource(sh, 1, &c.as_ptr(), std::ptr::null());
            gl::CompileShader(sh);
            let mut ok = 0;
            gl::GetShaderiv(sh, gl::COMPILE_STATUS, &mut ok);
            if ok == 0 {
                let mut buf = vec![0u8; 2048];
                let mut n = 0;
                gl::GetShaderInfoLog(sh, buf.len() as i32, &mut n, buf.as_mut_ptr() as *mut _);
                return Err(String::from_utf8_lossy(&buf[..n as usize]).to_string());
            }
            Ok(sh)
        }
    }

    impl Gfx {
        fn new(es: bool) -> Result<Gfx, String> {
            let (head, vin, vout, fin, fout) = if es {
                ("#version 300 es\nprecision mediump float;\n", "in", "out", "in", "out vec4 o;")
            } else {
                ("#version 150\n", "in", "out", "in", "out vec4 o;")
            };
            let vs = format!("{head}{vin} vec2 p; {vout} vec2 uv; void main() {{ uv = vec2(p.x * 0.5 + 0.5, 0.5 - p.y * 0.5); gl_Position = vec4(p, 0.0, 1.0); }}");
            let fs = format!("{head}uniform sampler2D t; {fin} vec2 uv; {fout} void main() {{ o = texture(t, uv); }}");
            unsafe {
                let prog = gl::CreateProgram();
                gl::AttachShader(prog, compile(gl::VERTEX_SHADER, &vs)?);
                gl::AttachShader(prog, compile(gl::FRAGMENT_SHADER, &fs)?);
                gl::BindAttribLocation(prog, 0, c"p".as_ptr());
                gl::LinkProgram(prog);
                let mut vao = 0;
                let mut vbo = 0;
                gl::GenVertexArrays(1, &mut vao);
                gl::BindVertexArray(vao);
                gl::GenBuffers(1, &mut vbo);
                gl::BindBuffer(gl::ARRAY_BUFFER, vbo);
                let quad: [f32; 8] = [-1.0, -1.0, 1.0, -1.0, -1.0, 1.0, 1.0, 1.0];
                gl::BufferData(gl::ARRAY_BUFFER, 32, quad.as_ptr() as *const _, gl::STATIC_DRAW);
                gl::EnableVertexAttribArray(0);
                gl::VertexAttribPointer(0, 2, gl::FLOAT, gl::FALSE, 0, std::ptr::null());
                let mut tex = 0;
                gl::GenTextures(1, &mut tex);
                gl::BindTexture(gl::TEXTURE_2D, tex);
                gl::TexParameteri(gl::TEXTURE_2D, gl::TEXTURE_MIN_FILTER, gl::NEAREST as i32);
                gl::TexParameteri(gl::TEXTURE_2D, gl::TEXTURE_MAG_FILTER, gl::NEAREST as i32);
                gl::TexParameteri(gl::TEXTURE_2D, gl::TEXTURE_WRAP_S, gl::CLAMP_TO_EDGE as i32);
                gl::TexParameteri(gl::TEXTURE_2D, gl::TEXTURE_WRAP_T, gl::CLAMP_TO_EDGE as i32);
                let mut glow_tex = 0;
                gl::GenTextures(1, &mut glow_tex);
                gl::BindTexture(gl::TEXTURE_2D, glow_tex);
                gl::TexParameteri(gl::TEXTURE_2D, gl::TEXTURE_MIN_FILTER, gl::LINEAR as i32);
                gl::TexParameteri(gl::TEXTURE_2D, gl::TEXTURE_MAG_FILTER, gl::LINEAR as i32);
                gl::TexParameteri(gl::TEXTURE_2D, gl::TEXTURE_WRAP_S, gl::CLAMP_TO_EDGE as i32);
                gl::TexParameteri(gl::TEXTURE_2D, gl::TEXTURE_WRAP_T, gl::CLAMP_TO_EDGE as i32);
                Ok(Gfx { prog, vao, tex, seq: 0, tw: 0, th: 0, aspect: 4.0 / 3.0, chain: None, shader_seq: 0, glow_tex, glow_seq: 0 })
            }
        }

        fn draw_game(&mut self, src: &crate::engine::Shared, w: i32, h: i32) {
            unsafe {
                let mut target = 0i32;
                gl::GetIntegerv(gl::FRAMEBUFFER_BINDING, &mut target);
                // the player's shader (built again when it changes)
                {
                    let set = src.shader.lock().unwrap();
                    if self.chain.is_none() || set.seq != self.shader_seq {
                        self.shader_seq = set.seq;
                        let bundle = match &set.preset {
                            Some((preset, files)) => crate::shader::Bundle { preset: preset.clone(), files: files.clone() },
                            None => crate::shader::Bundle::stock(),
                        };
                        self.chain = None;
                        self.chain = match crate::shader::Chain::new(&bundle, set.smooth) {
                            Ok(c) => {
                                let mut st = src.status.lock().unwrap();
                                if st.starts_with("shader: ") {
                                    st.clear();
                                }
                                Some(c)
                            }
                            Err(e) => {
                                crate::config::log(&format!("embed: shader failed, showing the picture as it is: {e}"));
                                *src.status.lock().unwrap() = format!("shader: {e}");
                                crate::shader::Chain::new(&crate::shader::Bundle::stock(), set.smooth).ok()
                            }
                        };
                        self.seq = 0; // (the frame again, into the new chain)
                    }
                }
                let Some(chain) = self.chain.as_mut() else { return };
                {
                    let f = src.frame.lock().unwrap();
                    if f.seq != self.seq && f.width > 0 {
                        chain.upload(f.width, f.height, &f.rgba);
                        (self.tw, self.th) = (f.width, f.height);
                        self.seq = f.seq;
                        self.aspect = f.aspect;
                        chain.rotation = f.rotation;
                    }
                }
                gl::BindFramebuffer(gl::FRAMEBUFFER, target as u32);
                gl::Viewport(0, 0, w, h);
                gl::ClearColor(0.0, 0.0, 0.0, 1.0);
                gl::Clear(gl::COLOR_BUFFER_BIT);
                if self.tw == 0 {
                    return;
                }
                // the glow beside the picture: its small picture stretched over the whole layer
                crate::engine::glow::step(src);
                {
                    use crate::engine::glow::{H as GH, W as GW};
                    let g = src.glow.lock().unwrap();
                    if g.on {
                        gl::ActiveTexture(gl::TEXTURE0);
                        gl::BindTexture(gl::TEXTURE_2D, self.glow_tex);
                        if g.seq != self.glow_seq {
                            self.glow_seq = g.seq;
                            gl::PixelStorei(gl::UNPACK_ALIGNMENT, 4);
                            gl::TexImage2D(gl::TEXTURE_2D, 0, gl::RGBA8 as i32, GW as i32, GH as i32, 0, gl::RGBA, gl::UNSIGNED_BYTE, g.px.as_ptr() as *const _);
                        }
                        gl::UseProgram(self.prog);
                        gl::BindVertexArray(self.vao);
                        gl::Disable(gl::BLEND);
                        gl::DrawArrays(gl::TRIANGLE_STRIP, 0, 4);
                    }
                }
                let vp = match *src.layout.lock().unwrap() {
                    // where the player page puts the game (device pixels, from the top left)
                    Some([x, y, rw, rh]) => [x.round() as i32, (h as f32 - y - rh).round() as i32, rw.round() as i32, rh.round() as i32],
                    // the biggest rectangle of the game's shape that fits, centered
                    None => {
                        let (mut vw, mut vh) = (w as f32, w as f32 / self.aspect);
                        if vh > h as f32 {
                            (vw, vh) = (h as f32 * self.aspect, h as f32);
                        }
                        [((w as f32 - vw) / 2.0) as i32, ((h as f32 - vh) / 2.0) as i32, vw as i32, vh as i32]
                    }
                };
                chain.render(vp, target as u32, true);
            }
        }
    }
}

#[cfg(windows)]
pub mod win {
    //! Windows: a Direct3D swap chain in a DirectComposition visual placed
    //! behind the window's child windows; WebView2 (one of those children),
    //! with a transparent background, draws the page over it.

    use std::time::Instant;
    use windows::core::Interface;
    use windows::Win32::Foundation::{HWND, RECT};
    use windows::Win32::Graphics::Direct3D::D3D_DRIVER_TYPE_HARDWARE;
    use windows::Win32::Graphics::Direct3D11::*;
    use windows::Win32::Graphics::DirectComposition::*;
    use windows::Win32::Graphics::Dxgi::Common::*;
    use windows::Win32::Graphics::Dxgi::*;
    use windows::Win32::UI::WindowsAndMessaging::GetClientRect;

    /// Make the WebView2 background see-through.
    pub fn transparent_webview(controller: &webview2_com::Microsoft::Web::WebView2::Win32::ICoreWebView2Controller) {
        use webview2_com::Microsoft::Web::WebView2::Win32::{ICoreWebView2Controller2, COREWEBVIEW2_COLOR};
        match controller.cast::<ICoreWebView2Controller2>() {
            Ok(c2) => unsafe {
                let r = c2.SetDefaultBackgroundColor(COREWEBVIEW2_COLOR { A: 0, R: 0, G: 0, B: 0 });
                eprintln!("embed: transparent web view: {r:?}");
            },
            Err(e) => eprintln!("embed: no ICoreWebView2Controller2: {e}"),
        }
    }

    fn size(hwnd: HWND) -> (u32, u32) {
        let mut r = RECT::default();
        unsafe {
            let _ = GetClientRect(hwnd, &mut r);
        }
        (((r.right - r.left).max(1)) as u32, ((r.bottom - r.top).max(1)) as u32)
    }

    /// Draw the test picture behind the window's children, on a thread of its
    /// own; `report` gets the frame rate every two seconds.
    pub fn attach(hwnd_raw: isize, report: impl Fn(String) + Send + 'static) {
        std::thread::spawn(move || {
            if let Err(e) = run(HWND(hwnd_raw as *mut _), &report) {
                report(format!("failed: {e}"));
                eprintln!("embed: {e}");
            }
        });
    }

    fn run(hwnd: HWND, report: &dyn Fn(String)) -> windows::core::Result<()> {
        unsafe {
            let mut device: Option<ID3D11Device> = None;
            let mut ctx: Option<ID3D11DeviceContext> = None;
            D3D11CreateDevice(
                None,
                D3D_DRIVER_TYPE_HARDWARE,
                windows::Win32::Foundation::HMODULE::default(),
                D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                None,
                D3D11_SDK_VERSION,
                Some(&mut device),
                None,
                Some(&mut ctx),
            )?;
            let device = device.unwrap();
            let ctx: ID3D11DeviceContext1 = ctx.unwrap().cast()?;
            let dxgi: IDXGIDevice = device.cast()?;
            let adapter = dxgi.GetAdapter()?;
            let desc = adapter.GetDesc()?;
            let gpu = String::from_utf16_lossy(&desc.Description).trim_end_matches('\0').to_string();
            let factory: IDXGIFactory2 = adapter.GetParent()?;

            let (mut w, mut h) = size(hwnd);
            let sd = DXGI_SWAP_CHAIN_DESC1 {
                Width: w,
                Height: h,
                Format: DXGI_FORMAT_B8G8R8A8_UNORM,
                SampleDesc: DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
                BufferUsage: DXGI_USAGE_RENDER_TARGET_OUTPUT,
                BufferCount: 2,
                Scaling: DXGI_SCALING_STRETCH,
                SwapEffect: DXGI_SWAP_EFFECT_FLIP_SEQUENTIAL,
                AlphaMode: DXGI_ALPHA_MODE_IGNORE,
                ..Default::default()
            };
            let swap = factory.CreateSwapChainForComposition(&device, &sd, None)?;

            let dcomp: IDCompositionDevice = DCompositionCreateDevice(&dxgi)?;
            // FALSE: under the window's child windows (the web view)
            let target = dcomp.CreateTargetForHwnd(hwnd, false)?;
            let visual = dcomp.CreateVisual()?;
            visual.SetContent(&swap)?;
            target.SetRoot(&visual)?;
            dcomp.Commit()?;

            let start = Instant::now();
            let mut frames = 0u32;
            let mut last = Instant::now();
            loop {
                let (nw, nh) = size(hwnd);
                if (nw, nh) != (w, h) {
                    (w, h) = (nw, nh);
                    swap.ResizeBuffers(0, w, h, DXGI_FORMAT_UNKNOWN, DXGI_SWAP_CHAIN_FLAG(0))?;
                }
                let back: ID3D11Texture2D = swap.GetBuffer(0)?;
                let mut rtv: Option<ID3D11RenderTargetView> = None;
                device.CreateRenderTargetView(&back, None, Some(&mut rtv))?;
                let rtv = rtv.unwrap();
                let t = start.elapsed().as_secs_f32();
                let bg = [0.10 + 0.08 * (t * 0.7).sin(), 0.05, 0.25 + 0.1 * (t * 0.5).cos(), 1.0];
                ctx.ClearView(&rtv, &bg, None);
                let s = (h / 5).max(20) as i32;
                let x = ((w as i32 - s) as f32 * (0.5 + 0.5 * (t * 1.3).sin())) as i32;
                let y = ((h as i32 - s) as f32 * (0.5 + 0.4 * (t * 0.9).cos())) as i32;
                let r = [RECT { left: x, top: y, right: x + s, bottom: y + s }];
                ctx.ClearView(&rtv, &[1.0, 0.75, 0.1, 1.0], Some(&r));
                drop(rtv);
                drop(back);
                swap.Present(1, DXGI_PRESENT(0)).ok()?;
                frames += 1;
                if last.elapsed().as_secs_f32() >= 2.0 {
                    let fps = frames as f32 / last.elapsed().as_secs_f32();
                    report(format!("{fps:.1} frames/s · {w}x{h} · {gpu}"));
                    frames = 0;
                    last = Instant::now();
                }
            }
        }
    }

    /// Show the engine's frames: the swap chain is the game's own size, and
    /// DirectComposition scales it (sharp pixels) to the biggest rectangle of
    /// the game's shape that fits the window, over a black background.
    pub fn attach_engine(hwnd_raw: isize, src: std::sync::Arc<crate::engine::Shared>, report: impl Fn(String) + Send + 'static) {
        attach_layer(hwnd_raw, move || Some(src.clone()), report);
    }

    /// The window's game layer for good: it shows whichever game `current` gives
    /// (nothing, under the page, when there is none).
    pub fn attach_layer(
        hwnd_raw: isize,
        current: impl Fn() -> Option<std::sync::Arc<crate::engine::Shared>> + Send + 'static,
        report: impl Fn(String) + Send + 'static,
    ) {
        std::thread::spawn(move || {
            // shaders through OpenGL into Direct3D; without that, the picture as it is
            match run_engine_gl(HWND(hwnd_raw as *mut _), &current, &report) {
                Ok(()) => return,
                Err(e) => crate::config::log(&format!("embed: no OpenGL layer ({e}); the picture without shaders")),
            }
            if let Err(e) = run_engine(HWND(hwnd_raw as *mut _), &current, &report) {
                report(format!("failed: {e}"));
                eprintln!("embed: {e}");
            }
        });
    }

/// The game layer with the player's shaders: the shader runner (OpenGL, its
    /// own context) draws into a Direct3D texture the size of the game's place
    /// on the screen, copied into a swap chain of that size, which
    /// DirectComposition puts there, under the page. Err before anything is
    /// shown: the caller falls back to the plain layer.
    fn run_engine_gl(
        hwnd: HWND,
        current: &dyn Fn() -> Option<std::sync::Arc<crate::engine::Shared>>,
        report: &dyn Fn(String),
    ) -> Result<(), String> {
        let e = |x: windows::core::Error| x.to_string();
        unsafe {
            let mut device: Option<ID3D11Device> = None;
            let mut ctx: Option<ID3D11DeviceContext> = None;
            D3D11CreateDevice(
                None,
                D3D_DRIVER_TYPE_HARDWARE,
                windows::Win32::Foundation::HMODULE::default(),
                D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                None,
                D3D11_SDK_VERSION,
                Some(&mut device),
                None,
                Some(&mut ctx),
            )
            .map_err(e)?;
            let device = device.unwrap();
            let ctx = ctx.unwrap();
            let _wgl = crate::wingl::Wgl::new()?;
            let interop = crate::wingl::Interop::open(device.as_raw())?;
            let dxgi: IDXGIDevice = device.cast().map_err(e)?;
            let adapter = dxgi.GetAdapter().map_err(e)?;
            let factory: IDXGIFactory2 = adapter.GetParent().map_err(e)?;
            let gpu = crate::wingl::Wgl::renderer();

            let dcomp: IDCompositionDevice = DCompositionCreateDevice(&dxgi).map_err(e)?;
            let target = dcomp.CreateTargetForHwnd(hwnd, false).map_err(e)?;
            let root = dcomp.CreateVisual().map_err(e)?;
            let bg_visual = dcomp.CreateVisual().map_err(e)?;
            let bg = swapchain(&factory, &device, crate::engine::glow::W as u32, crate::engine::glow::H as u32).map_err(e)?;
            {
                let back: ID3D11Texture2D = bg.GetBuffer(0).map_err(e)?;
                let mut rtv: Option<ID3D11RenderTargetView> = None;
                device.CreateRenderTargetView(&back, None, Some(&mut rtv)).map_err(e)?;
                let c1: ID3D11DeviceContext1 = ctx.cast().map_err(e)?;
                c1.ClearView(&rtv.unwrap(), &[0.0, 0.0, 0.0, 1.0], None);
                bg.Present(0, DXGI_PRESENT(0)).ok().map_err(e)?;
            }
            bg_visual.SetContent(&bg).map_err(e)?;
            bg_visual.SetBitmapInterpolationMode(DCOMPOSITION_BITMAP_INTERPOLATION_MODE_LINEAR).map_err(e)?;
            let game_visual = dcomp.CreateVisual().map_err(e)?;
            root.AddVisual(&bg_visual, false, None).map_err(e)?;
            root.AddVisual(&game_visual, true, &bg_visual).map_err(e)?;
            target.SetRoot(&root).map_err(e)?;
            dcomp.Commit().map_err(e)?;
            crate::config::log(&format!("embed: OpenGL game layer on {gpu}"));

            // what the picture goes into, for the current size
            struct Out {
                swap: IDXGISwapChain1,
                tex: ID3D11Texture2D,
                gltex: u32,
                fbo: u32,
                obj: windows::Win32::Foundation::HANDLE,
                w: u32,
                h: u32,
            }
            let mut out: Option<Out> = None;
            let drop_out = |o: Out| {
                interop.unregister(o.obj);
                gl::DeleteFramebuffers(1, &o.fbo);
                gl::DeleteTextures(1, &o.gltex);
            };
            let mut chain: Option<crate::shader::Chain> = None;
            let mut shader_seq = u64::MAX;
            let mut game: Option<std::sync::Arc<crate::engine::Shared>> = None;
            let mut seq = 0u64;
            let mut placed = [0i32; 4];
            let mut aspect = 4.0f32 / 3.0;
            let mut glow_seen = 0u64;
            let mut glow_drawn = u64::MAX;
            let glow = GlowQuad::new()?;
            let mut frames = 0u32;
            let mut last = Instant::now();
            loop {
                let now = current();
                let same = match (&now, &game) {
                    (Some(a), Some(b)) => std::sync::Arc::ptr_eq(a, b),
                    (None, None) => true,
                    _ => false,
                };
                if !same {
                    game = now;
                    seq = 0;
                    shader_seq = u64::MAX;
                    chain = None;
                    if game.is_none() {
                        game_visual.SetContent(None).map_err(e)?;
                        if let Some(o) = out.take() {
                            drop_out(o);
                        }
                        dcomp.Commit().map_err(e)?;
                    }
                }
                // (the layer under the page with no game: black; a game's glow is in its own picture)
                if game.is_none() {
                    show_glow(None, &bg, &ctx, &mut glow_seen);
                }
                let Some(src) = game.clone() else {
                    std::thread::sleep(std::time::Duration::from_millis(50));
                    continue;
                };
                let mut redraw = false;
                // the player's shader
                {
                    let set = src.shader.lock().unwrap();
                    if chain.is_none() || set.seq != shader_seq {
                        shader_seq = set.seq;
                        let bundle = match &set.preset {
                            Some((preset, files)) => crate::shader::Bundle { preset: preset.clone(), files: files.clone() },
                            None => crate::shader::Bundle::stock(),
                        };
                        chain = None;
                        chain = match crate::shader::Chain::new(&bundle, set.smooth) {
                            Ok(c) => {
                                let mut st = src.status.lock().unwrap();
                                if st.starts_with("shader: ") {
                                    st.clear();
                                }
                                Some(c)
                            }
                            Err(err) => {
                                crate::config::log(&format!("embed: shader failed, showing the picture as it is: {err}"));
                                *src.status.lock().unwrap() = format!("shader: {err}");
                                crate::shader::Chain::new(&crate::shader::Bundle::stock(), set.smooth).ok()
                            }
                        };
                        seq = 0;
                    }
                }
                let Some(ch) = chain.as_mut() else {
                    std::thread::sleep(std::time::Duration::from_millis(50));
                    continue;
                };
                {
                    let f = src.frame.lock().unwrap();
                    if f.seq != seq && f.width > 0 {
                        ch.upload(f.width, f.height, &f.rgba);
                        seq = f.seq;
                        aspect = f.aspect;
                        ch.rotation = f.rotation;
                        redraw = true;
                    }
                }
                if seq == 0 {
                    std::thread::sleep(std::time::Duration::from_millis(1));
                    continue;
                }
                // where it goes (device pixels from the top left)
                let (ww, wh) = size(hwnd);
                let r = match *src.layout.lock().unwrap() {
                    Some([x, y, w, h]) => [x.round() as i32, y.round() as i32, w.round().max(1.0) as i32, h.round().max(1.0) as i32],
                    None => {
                        let (mut vw, mut vh) = (ww as f32, ww as f32 / aspect);
                        if vh > wh as f32 {
                            (vw, vh) = (wh as f32 * aspect, wh as f32);
                        }
                        [((ww as f32 - vw) / 2.0) as i32, ((wh as f32 - vh) / 2.0) as i32, vw as i32, vh as i32]
                    }
                };
                // (the layer is the whole window, the game drawn at its place in it, with the glow
                // around it: one picture with nothing moved or scaled by DirectComposition, so
                // window capture (OBS, Discord) sees it as the screen does)
                if r != placed || out.as_ref().map(|o| (o.w, o.h)) != Some((ww, wh)) {
                    let (w, h) = (ww, wh);
                    if out.as_ref().map(|o| (o.w, o.h)) != Some((w, h)) {
                        if let Some(o) = out.take() {
                            drop_out(o);
                        }
                        let swap = swapchain(&factory, &device, w, h).map_err(e)?;
                        let desc = D3D11_TEXTURE2D_DESC {
                            Width: w,
                            Height: h,
                            MipLevels: 1,
                            ArraySize: 1,
                            Format: DXGI_FORMAT_R8G8B8A8_UNORM,
                            SampleDesc: DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
                            Usage: D3D11_USAGE_DEFAULT,
                            BindFlags: (D3D11_BIND_RENDER_TARGET.0 | D3D11_BIND_SHADER_RESOURCE.0) as u32,
                            ..Default::default()
                        };
                        let mut tex: Option<ID3D11Texture2D> = None;
                        device.CreateTexture2D(&desc, None, Some(&mut tex)).map_err(e)?;
                        let tex = tex.unwrap();
                        let mut gltex = 0;
                        gl::GenTextures(1, &mut gltex);
                        let obj = interop.register(tex.as_raw(), gltex).ok_or("wglDXRegisterObjectNV refused the texture")?;
                        let mut fbo = 0;
                        gl::GenFramebuffers(1, &mut fbo);
                        gl::BindFramebuffer(gl::FRAMEBUFFER, fbo);
                        gl::FramebufferTexture2D(gl::FRAMEBUFFER, gl::COLOR_ATTACHMENT0, gl::TEXTURE_2D, gltex, 0);
                        gl::BindFramebuffer(gl::FRAMEBUFFER, 0);
                        game_visual.SetContent(&swap).map_err(e)?;
                        game_visual.SetOffsetX2(0.0).map_err(e)?;
                        game_visual.SetOffsetY2(0.0).map_err(e)?;
                        dcomp.Commit().map_err(e)?;
                        out = Some(Out { swap, tex, gltex, fbo, obj, w, h });
                    }
                    placed = r;
                    redraw = true;
                }
                // the glow changed: drawn again too
                {
                    crate::engine::glow::step(&src);
                    let g = src.glow.lock().unwrap();
                    if g.seq != glow_drawn {
                        redraw = true;
                    }
                }
                if !redraw {
                    std::thread::sleep(std::time::Duration::from_millis(1));
                    continue;
                }
                let o = out.as_mut().unwrap();
                if interop.lock(&mut o.obj) {
                    gl::BindFramebuffer(gl::FRAMEBUFFER, o.fbo);
                    gl::Viewport(0, 0, o.w as i32, o.h as i32);
                    gl::ClearColor(0.0, 0.0, 0.0, 1.0);
                    gl::Clear(gl::COLOR_BUFFER_BIT);
                    {
                        let g = src.glow.lock().unwrap();
                        glow_drawn = g.seq;
                        if g.on {
                            glow.draw(&g.px);
                        }
                    }
                    // (GL's first row is the texture's top here: the place as it is)
                    ch.render([placed[0], placed[1], placed[2], placed[3]], o.fbo, false);
                    gl::Flush();
                    interop.unlock(&mut o.obj);
                    let back: ID3D11Texture2D = o.swap.GetBuffer(0).map_err(e)?;
                    ctx.CopyResource(&back, &o.tex);
                    o.swap.Present(1, DXGI_PRESENT(0)).ok().map_err(e)?;
                }
                frames += 1;
                if last.elapsed().as_secs_f32() >= 2.0 {
                    let fps = frames as f32 / last.elapsed().as_secs_f32();
                    report(format!("{fps:.1} frames/s drawn (OpenGL) · {}x{} · {gpu}", r[2], r[3]));
                    frames = 0;
                    last = Instant::now();
                }
            }
        }
    }

    /// The glow beside the picture (engine/glow.rs), stretched smoothly over the whole layer.
    struct GlowQuad {
        prog: u32,
        vao: u32,
        tex: u32,
    }

    impl GlowQuad {
        unsafe fn new() -> Result<GlowQuad, String> {
            let compile = |kind: u32, src: &str| -> Result<u32, String> {
                let sh = gl::CreateShader(kind);
                let c = std::ffi::CString::new(src).unwrap();
                gl::ShaderSource(sh, 1, &c.as_ptr(), std::ptr::null());
                gl::CompileShader(sh);
                let mut ok = 0;
                gl::GetShaderiv(sh, gl::COMPILE_STATUS, &mut ok);
                if ok == 0 {
                    let mut buf = vec![0u8; 2048];
                    let mut n = 0;
                    gl::GetShaderInfoLog(sh, buf.len() as i32, &mut n, buf.as_mut_ptr() as *mut _);
                    return Err(format!("glow shader: {}", String::from_utf8_lossy(&buf[..n.max(0) as usize])));
                }
                Ok(sh)
            };
            // (GL's first row is the layer's top: the glow's first row there too)
            let vs = "#version 130\nin vec2 p; out vec2 uv; void main() { uv = vec2(p.x * 0.5 + 0.5, p.y * 0.5 + 0.5); gl_Position = vec4(p, 0.0, 1.0); }";
            let fs = "#version 130\nuniform sampler2D t; in vec2 uv; out vec4 o; void main() { o = vec4(texture(t, uv).rgb, 1.0); }";
            let prog = gl::CreateProgram();
            gl::AttachShader(prog, compile(gl::VERTEX_SHADER, vs)?);
            gl::AttachShader(prog, compile(gl::FRAGMENT_SHADER, fs)?);
            gl::BindAttribLocation(prog, 0, c"p".as_ptr());
            gl::LinkProgram(prog);
            let mut vao = 0;
            let mut vbo = 0;
            gl::GenVertexArrays(1, &mut vao);
            gl::BindVertexArray(vao);
            gl::GenBuffers(1, &mut vbo);
            gl::BindBuffer(gl::ARRAY_BUFFER, vbo);
            let quad: [f32; 8] = [-1.0, -1.0, 1.0, -1.0, -1.0, 1.0, 1.0, 1.0];
            gl::BufferData(gl::ARRAY_BUFFER, 32, quad.as_ptr() as *const _, gl::STATIC_DRAW);
            gl::EnableVertexAttribArray(0);
            gl::VertexAttribPointer(0, 2, gl::FLOAT, gl::FALSE, 0, std::ptr::null());
            let mut tex = 0;
            gl::GenTextures(1, &mut tex);
            gl::BindTexture(gl::TEXTURE_2D, tex);
            gl::TexParameteri(gl::TEXTURE_2D, gl::TEXTURE_MIN_FILTER, gl::LINEAR as i32);
            gl::TexParameteri(gl::TEXTURE_2D, gl::TEXTURE_MAG_FILTER, gl::LINEAR as i32);
            gl::TexParameteri(gl::TEXTURE_2D, gl::TEXTURE_WRAP_S, gl::CLAMP_TO_EDGE as i32);
            gl::TexParameteri(gl::TEXTURE_2D, gl::TEXTURE_WRAP_T, gl::CLAMP_TO_EDGE as i32);
            Ok(GlowQuad { prog, vao, tex })
        }

        /// Draw it over the bound framebuffer's viewport (`px`: RGBA, glow::W x glow::H).
        unsafe fn draw(&self, px: &[u8]) {
            use crate::engine::glow::{H as GH, W as GW};
            gl::ActiveTexture(gl::TEXTURE0);
            gl::BindTexture(gl::TEXTURE_2D, self.tex);
            gl::PixelStorei(gl::UNPACK_ALIGNMENT, 4);
            gl::TexImage2D(gl::TEXTURE_2D, 0, gl::RGBA8 as i32, GW as i32, GH as i32, 0, gl::RGBA, gl::UNSIGNED_BYTE, px.as_ptr() as *const _);
            gl::UseProgram(self.prog);
            gl::BindVertexArray(self.vao);
            gl::Disable(gl::BLEND);
            gl::Disable(gl::SCISSOR_TEST);
            gl::DrawArrays(gl::TRIANGLE_STRIP, 0, 4);
        }
    }

    /// The background behind the game: the glow beside the picture (engine/glow.rs), a
    /// small picture DirectComposition stretches (smoothly) over the window; black
    /// with no game or with the glow off. `seen`: the glow last shown (u64::MAX: none yet).
    unsafe fn show_glow(src: Option<&crate::engine::Shared>, bg: &IDXGISwapChain1, ctx: &ID3D11DeviceContext, seen: &mut u64) {
        use crate::engine::glow::W as GW;
        let black = || [0u8, 0, 0, 255].repeat(crate::engine::glow::W * crate::engine::glow::H);
        let (seq, px) = match src {
            Some(src) => {
                crate::engine::glow::step(src);
                let g = src.glow.lock().unwrap();
                if g.seq == *seen {
                    return;
                }
                (g.seq, g.px.clone())
            }
            None if *seen == 0 => return,
            None => (0, black()),
        };
        *seen = seq;
        if let Ok(back) = bg.GetBuffer::<ID3D11Texture2D>(0) {
            ctx.UpdateSubresource(&back, 0, None, px.as_ptr() as *const _, (GW * 4) as u32, 0);
            let _ = bg.Present(0, DXGI_PRESENT(0));
        }
    }

    fn swapchain(factory: &IDXGIFactory2, device: &ID3D11Device, w: u32, h: u32) -> windows::core::Result<IDXGISwapChain1> {
        let sd = DXGI_SWAP_CHAIN_DESC1 {
            Width: w,
            Height: h,
            Format: DXGI_FORMAT_R8G8B8A8_UNORM,
            SampleDesc: DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
            BufferUsage: DXGI_USAGE_RENDER_TARGET_OUTPUT,
            BufferCount: 2,
            Scaling: DXGI_SCALING_STRETCH,
            SwapEffect: DXGI_SWAP_EFFECT_FLIP_SEQUENTIAL,
            AlphaMode: DXGI_ALPHA_MODE_IGNORE,
            ..Default::default()
        };
        unsafe { factory.CreateSwapChainForComposition(device, &sd, None) }
    }

    fn run_engine(
        hwnd: HWND,
        current: &dyn Fn() -> Option<std::sync::Arc<crate::engine::Shared>>,
        report: &dyn Fn(String),
    ) -> windows::core::Result<()> {
        use windows_numerics::Matrix3x2;
        unsafe {
            let mut device: Option<ID3D11Device> = None;
            let mut ctx: Option<ID3D11DeviceContext> = None;
            D3D11CreateDevice(
                None,
                D3D_DRIVER_TYPE_HARDWARE,
                windows::Win32::Foundation::HMODULE::default(),
                D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                None,
                D3D11_SDK_VERSION,
                Some(&mut device),
                None,
                Some(&mut ctx),
            )?;
            let device = device.unwrap();
            let ctx: ID3D11DeviceContext1 = ctx.unwrap().cast()?;
            let dxgi: IDXGIDevice = device.cast()?;
            let adapter = dxgi.GetAdapter()?;
            let gpu = String::from_utf16_lossy(&adapter.GetDesc()?.Description).trim_end_matches('\0').to_string();
            let factory: IDXGIFactory2 = adapter.GetParent()?;

            let dcomp: IDCompositionDevice = DCompositionCreateDevice(&dxgi)?;
            let target = dcomp.CreateTargetForHwnd(hwnd, false)?;
            let root = dcomp.CreateVisual()?;
            // black behind the game: an 8x8 black picture stretched to the window
            let bg_visual = dcomp.CreateVisual()?;
            let bg = swapchain(&factory, &device, crate::engine::glow::W as u32, crate::engine::glow::H as u32)?;
            {
                let back: ID3D11Texture2D = bg.GetBuffer(0)?;
                let mut rtv: Option<ID3D11RenderTargetView> = None;
                device.CreateRenderTargetView(&back, None, Some(&mut rtv))?;
                ctx.ClearView(&rtv.unwrap(), &[0.0, 0.0, 0.0, 1.0], None);
                bg.Present(0, DXGI_PRESENT(0)).ok()?;
            }
            bg_visual.SetContent(&bg)?;
            bg_visual.SetBitmapInterpolationMode(DCOMPOSITION_BITMAP_INTERPOLATION_MODE_LINEAR)?;
            let game_visual = dcomp.CreateVisual()?;
            game_visual.SetBitmapInterpolationMode(DCOMPOSITION_BITMAP_INTERPOLATION_MODE_NEAREST_NEIGHBOR)?;
            root.AddVisual(&bg_visual, false, None)?;
            root.AddVisual(&game_visual, true, &bg_visual)?;
            target.SetRoot(&root)?;
            dcomp.Commit()?;

            let mut swap: Option<IDXGISwapChain1> = None;
            let (mut gw, mut gh) = (0u32, 0u32);
            let mut seq = 0u64;
            let mut layout = (0u32, 0u32, 0u32, 0u32, 0.0f32);
            let mut glow_seen = 0u64;
            let mut frames = 0u32;
            let mut last = Instant::now();
            let mut game: Option<std::sync::Arc<crate::engine::Shared>> = None;
            loop {
                // the game being played (a new one: start over with its frames)
                let now = current();
                let same = match (&now, &game) {
                    (Some(a), Some(b)) => std::sync::Arc::ptr_eq(a, b),
                    (None, None) => true,
                    _ => false,
                };
                if !same {
                    game = now;
                    (gw, gh, seq) = (0, 0, 0);
                    if game.is_none() {
                        game_visual.SetContent(None)?;
                        swap = None;
                        dcomp.Commit()?;
                    }
                }
                show_glow(game.as_deref(), &bg, &ctx, &mut glow_seen);
                let Some(src) = game.clone() else {
                    std::thread::sleep(std::time::Duration::from_millis(50));
                    continue;
                };
                // wait for a new frame
                let (fw, fh, aspect) = {
                    let f = src.frame.lock().unwrap();
                    if f.seq == seq || f.width == 0 {
                        drop(f);
                        std::thread::sleep(std::time::Duration::from_millis(1));
                        continue;
                    }
                    seq = f.seq;
                    if (f.width, f.height) != (gw, gh) {
                        (gw, gh) = (f.width, f.height);
                        let sc = swapchain(&factory, &device, gw, gh)?;
                        game_visual.SetContent(&sc)?;
                        swap = Some(sc);
                        layout = (0, 0, 0, 0, 0.0); // lay out again
                    }
                    let back: ID3D11Texture2D = swap.as_ref().unwrap().GetBuffer(0)?;
                    ctx.UpdateSubresource(&back, 0, None, f.rgba.as_ptr() as *const _, f.width * 4, 0);
                    (f.width, f.height, f.aspect)
                };
                swap.as_ref().unwrap().Present(1, DXGI_PRESENT(0)).ok()?;
                // place it: the biggest rectangle of the game's shape that fits the window
                let (ww, wh) = size(hwnd);
                let page = *src.layout.lock().unwrap();
                let key = (ww, wh, fw, fh, aspect + page.map(|r| r[0] + r[1] * 3.0 + r[2] * 7.0 + r[3] * 11.0).unwrap_or(0.0));
                if layout != key {
                    layout = key;
                    let (ox, oy, vw, vh) = match page {
                        Some([x, y, w, h]) => (x, y, w, h),
                        None => {
                            let (mut vw, mut vh) = (ww as f32, ww as f32 / aspect);
                            if vh > wh as f32 {
                                (vw, vh) = (wh as f32 * aspect, wh as f32);
                            }
                            ((ww as f32 - vw) / 2.0, (wh as f32 - vh) / 2.0, vw, vh)
                        }
                    };
                    game_visual.SetTransform2(&Matrix3x2 { M11: vw / fw as f32, M12: 0.0, M21: 0.0, M22: vh / fh as f32, M31: ox, M32: oy })?;
                    bg_visual.SetTransform2(&Matrix3x2 { M11: ww as f32 / crate::engine::glow::W as f32, M12: 0.0, M21: 0.0, M22: wh as f32 / crate::engine::glow::H as f32, M31: 0.0, M32: 0.0 })?;
                    dcomp.Commit()?;
                }
                frames += 1;
                if last.elapsed().as_secs_f32() >= 2.0 {
                    let fps = frames as f32 / last.elapsed().as_secs_f32();
                    let core = *src.fps.lock().unwrap();
                    report(format!("{fps:.1} frames/s drawn, game {core:.1} · {fw}x{fh} · {gpu}"));
                    frames = 0;
                    last = Instant::now();
                }
            }
            Ok(())
        }
    }
}
