//! The RcadeStation engine: runs a libretro core (the same cores, with the
//! same patches, as the browser player) inside the app. Each frame goes to the
//! game layer under the web page (see embed.rs); sound to the sound card;
//! controller input comes from the web player.
//!
//! One game at a time, on a thread of its own. libretro calls back into the
//! frontend from inside the core's functions, on that thread, so what those
//! callbacks need lives in a thread-local.

mod audio;
mod ffi;
pub mod glow;
pub mod netpacket;
pub mod hw;
mod rewind;
mod stage;
mod step;
/// the size of netplay's input ring, as the page sends it
pub const STEP_RING_BYTES: usize = step::RING_BYTES;
pub mod stream;
mod vfs;

use ffi::*;
use std::cell::RefCell;
use std::collections::HashMap;
use std::ffi::{c_char, c_uint, c_void, CStr, CString};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

/// What to run.
#[derive(Clone, Debug)]
pub struct Spec {
    pub core: PathBuf,
    pub rom: PathBuf,
    pub system_dir: PathBuf,
    pub save_dir: PathBuf,
    /// the server's system id (how a game is picked from an archive)
    pub system: String,
    /// core options set by the player (others keep the core's defaults)
    pub options: HashMap<String, String>,
    /// keep a rewind history (the player asks for it on light systems, playing alone)
    pub rewind: bool,
    /// an online game (sync.js): the core is told before it loads the game (see netplay_marker)
    pub netplay: bool,
    /// a link cable: the other machine's game (the core runs both, cores/patches/gambatte.py ...)
    pub link_rom: Option<PathBuf>,
}

/// The newest frame, as RGBA, for the game layer.
#[derive(Default)]
pub struct Frame {
    pub width: u32,
    pub height: u32,
    pub rgba: Vec<u8>,
    /// counts frames, so the layer uploads only new ones
    pub seq: u64,
    /// the shape the picture should have on screen (width / height), turned already
    pub aspect: f32,
    /// quarter turns anticlockwise the core asked for (SET_ROTATION)
    pub rotation: u32,
}

/// Shared between the engine's thread, the game layer and the app.
#[derive(Default)]
pub struct Shared {
    pub frame: Mutex<Frame>,
    /// the file the core loaded (from an archive: the one picked)
    pub rom: Mutex<Option<PathBuf>>,
    /// RetroPad buttons held, per port (libretro's bit order)
    pub input: Mutex<[u16; 4]>,
    /// analog sticks per port: left x, left y, right x, right y (-32768..32767)
    pub analog: Mutex<[[i16; 4]; 4]>,
    /// controllers the app reads itself (Windows: an Xbox controller plugged in after the app
    /// started, which its web view never sees): buttons and sticks per port, added to the page's
    pub native: Mutex<[u16; 4]>,
    pub native_analog: Mutex<[[i16; 4]; 4]>,
    /// the computer keyboard, for cores that take it (Amstrad CPC): keys held, and key
    /// events not yet handed to the core
    pub keys: Mutex<Keys>,
    pub paused: AtomicBool,
    /// online play: frames run only when the page grants them (so a wait for the other
    /// player isn't a stuck core)
    pub stepping: AtomicBool,
    quit: AtomicBool,
    pub running: AtomicBool,
    /// the game started (its first frame was shown)
    pub started: AtomicBool,
    pub status: Mutex<String>,
    pub fps: Mutex<f64>,
    pub frames: std::sync::atomic::AtomicU64,
    /// where the game goes in the window, in device pixels (x, y, w, h); None: fit the window
    pub layout: Mutex<Option<[f32; 4]>>,
    /// the glow beside the picture (the player's option), made from the frames (glow.rs)
    pub glow: Mutex<glow::Glow>,
    /// 0..1
    pub volume: Mutex<f32>,
    /// fast-forward speed (1 = normal; 0 = as fast as it goes)
    pub speed: Mutex<f32>,
    /// the rewind button is held
    pub rewinding: AtomicBool,
    /// frames between rewind states (the player's rewind speed)
    pub rewind_granularity: std::sync::atomic::AtomicU32,
    /// the picture's shader, as the player asks (seq goes up at each change)
    pub shader: Mutex<ShaderSet>,
    /// the core's options: (key, description, values)
    pub options: Mutex<Vec<(String, String, Vec<String>)>>,
    /// what the core calls each pad button (SET_INPUT_DESCRIPTORS): (port, id, name), for the
    /// controller guide's per-game names (arcade boards: "Punch", "Kick")
    pub input_desc: Mutex<Vec<(u32, u32, String)>>,
    cmds: Mutex<Vec<(Cmd, std::sync::mpsc::Sender<Reply>)>>,
}

/// The keyboard as a core sees it, as RetroArch gives it: which keys are held (libretro's
/// RETROK_ numbers, polled as RETRO_DEVICE_KEYBOARD) and each press and release as an
/// event (RETRO_ENVIRONMENT_SET_KEYBOARD_CALLBACK).
#[derive(Default)]
pub struct Keys {
    held: [u64; 6],
    events: Vec<(bool, u32, u32, u16)>,
}

impl Keys {
    /// RETROK_LAST: the key numbers stop below it
    const LAST: u32 = 324;
    pub fn key(&mut self, code: u32, down: bool, character: u32, modifiers: u16) {
        if code == 0 || code >= Self::LAST {
            return;
        }
        let (w, b) = ((code / 64) as usize, code % 64);
        let was = self.held[w] >> b & 1 == 1;
        if down {
            self.held[w] |= 1 << b;
        } else {
            self.held[w] &= !(1 << b);
        }
        // (a key held down repeats: the core hears each, as from RetroArch; a release once)
        if down || was {
            self.events.push((down, code, character, modifiers));
        }
    }
    fn held(&self, code: c_uint) -> bool {
        code < Self::LAST && self.held[(code / 64) as usize] >> (code % 64) & 1 == 1
    }
}

/// the core's key event function, if it gave one
static KEY_CB: Mutex<Option<unsafe extern "C" fn(bool, c_uint, u32, u16)>> = Mutex::new(None);

/// Hand the core the key presses and releases since the last frame (on the engine's thread).
fn deliver_keys(sh: &Shared) {
    let events = std::mem::take(&mut sh.keys.lock().unwrap().events);
    let cb = *KEY_CB.lock().unwrap();
    if let Some(cb) = cb {
        for (down, code, ch, m) in events {
            unsafe { cb(down, code, ch, m) };
        }
    }
}

/// A shader preset from the player page: the preset's text and its files (None: the picture as it is).
#[derive(Default, Clone)]
pub struct ShaderSet {
    pub seq: u64,
    pub preset: Option<(String, std::collections::HashMap<String, Vec<u8>>)>,
    /// linear filtering where the preset doesn't say (the player's "smooth" setting)
    pub smooth: bool,
}

/// Things only the engine's thread may do (they call into the core).
#[derive(Debug)]
pub enum Cmd {
    Serialize,
    Unserialize(Vec<u8>),
    Reset,
    SetOption(String, String),
    SaveRam,
    /// the discs: how many, and which is in (two u32s, little-endian)
    Discs,
    /// put this disc in (from 0): the tray opened, the disc changed, the tray closed
    SetDisc(u32),
    /// netplay's step mode: a batch of ops, the input ring, and bytes the ops refer to
    /// (see step.rs); the reply is step.rs's
    Step { ops: Vec<serde_json::Value>, ring: Vec<u8>, body: Vec<u8> },
}

impl Cmd {
    fn name(&self) -> &'static str {
        match self {
            Cmd::Serialize => "save state",
            Cmd::Unserialize(_) => "load state",
            Cmd::Reset => "reset",
            Cmd::SetOption(..) => "core option",
            Cmd::SaveRam => "battery save",
            Cmd::Discs => "discs",
            Cmd::SetDisc(_) => "disc change",
            Cmd::Step { .. } => "netplay step",
        }
    }
}

#[derive(Debug)]
pub enum Reply {
    Ok,
    Bytes(Vec<u8>),
    Err(String),
}

impl Shared {
    pub fn stop(&self) {
        self.quit.store(true, Ordering::SeqCst);
    }

    /// Ask the engine's thread to do something, and wait for it (at most 5 s).
    pub fn call(&self, c: Cmd) -> Reply {
        if !self.running.load(Ordering::SeqCst) {
            return Reply::Err("No game is running".into());
        }
        let (tx, rx) = std::sync::mpsc::channel();
        self.cmds.lock().unwrap().push((c, tx));
        rx.recv_timeout(Duration::from_secs(5)).unwrap_or(Reply::Err("The game didn't answer".into()))
    }
}

/// Start a game; it runs until `stop()`.
pub fn start(spec: Spec) -> Arc<Shared> {
    let sh = Arc::new(Shared::default());
    *sh.volume.lock().unwrap() = 1.0;
    *sh.speed.lock().unwrap() = 1.0;
    sh.rewind_granularity.store(2, Ordering::Relaxed);
    let s2 = sh.clone();
    // the watchdog: a running game that makes no frame for 5 s gets a line in the log
    let w = sh.clone();
    std::thread::Builder::new()
        .name("engine-watch".into())
        .spawn(move || {
            let (mut last, mut since, mut told, mut seen) = (0u64, Instant::now(), false, 0u32);
            loop {
                std::thread::sleep(Duration::from_secs(1));
                // (ends with the game: stopped, or its thread finished)
                let running = w.running.load(Ordering::SeqCst);
                seen += 1;
                if w.quit.load(Ordering::SeqCst) || (!running && seen > 3) {
                    return;
                }
                let f = w.frames.load(Ordering::Relaxed);
                if f != last || w.paused.load(Ordering::SeqCst) || w.stepping.load(Ordering::SeqCst) {
                    (last, since, told) = (f, Instant::now(), false);
                } else if !told && since.elapsed() >= Duration::from_secs(5) {
                    told = true;
                    crate::config::log(&format!("engine: no frame for 5 s, {}", stage::describe()));
                    #[cfg(windows)]
                    for _ in 0..3 {
                        crate::config::log(&format!("engine: the engine's thread is {}", stage::where_now()));
                        std::thread::sleep(Duration::from_millis(300));
                    }
                }
            }
        })
        .ok();
    std::thread::Builder::new()
        .name("engine".into())
        .spawn(move || {
            stage::mark_engine_thread();
            s2.running.store(true, Ordering::SeqCst);
            // (a mistake in the engine ends the game with a message, not a frozen picture)
            let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| run(&spec, &s2)))
                .unwrap_or_else(|p| {
                    let m = p.downcast_ref::<String>().cloned().or_else(|| p.downcast_ref::<&str>().map(|s| s.to_string())).unwrap_or_default();
                    Err(format!("The engine stopped on an error ({m})"))
                });
            if let Err(e) = r {
                crate::config::log(&format!("engine: {e}"));
                *s2.status.lock().unwrap() = e;
            }
            s2.running.store(false, Ordering::SeqCst);
        })
        .expect("engine thread");
    sh
}

// ------------------------------------------------------------------ the core's thread

struct Ctx {
    sh: Arc<Shared>,
    pixfmt: c_uint,
    system_dir: CString,
    save_dir: CString,
    /// core option -> chosen value (kept alive: the core holds the pointer)
    vars: HashMap<String, CString>,
    overrides: HashMap<String, String>,
    vars_changed: bool,
    audio: audio::Audio,
    sample_rate: f64,
    aspect: f32,
    rotation: u32,
    /// the core opens its files through our file interface (so streaming discs can be read)
    vfs_taken: bool,
    /// the core's disc control (multi-disc games: from their .m3u)
    disks: Option<DiskControl>,
}

thread_local! {
    static CTX: RefCell<Option<Ctx>> = const { RefCell::new(None) };
}

fn with<R>(f: impl FnOnce(&mut Ctx) -> R) -> Option<R> {
    CTX.with(|c| c.borrow_mut().as_mut().map(f))
}

type Sym<T> = libloading::Symbol<'static, T>;

struct Core {
    _lib: &'static libloading::Library,
    run: Sym<unsafe extern "C" fn()>,
    unload_game: Sym<unsafe extern "C" fn()>,
    deinit: Sym<unsafe extern "C" fn()>,
    get_memory_data: Sym<unsafe extern "C" fn(c_uint) -> *mut c_void>,
    get_memory_size: Sym<unsafe extern "C" fn(c_uint) -> usize>,
    reset: Sym<unsafe extern "C" fn()>,
    serialize_size: Sym<unsafe extern "C" fn() -> usize>,
    serialize: Sym<unsafe extern "C" fn(*mut c_void, usize) -> bool>,
    unserialize: Sym<unsafe extern "C" fn(*const c_void, usize) -> bool>,
}

const MEMORY_SAVE_RAM: c_uint = 0;
const MEMORY_SYSTEM_RAM: c_uint = 2;

fn run(spec: &Spec, sh: &Arc<Shared>) -> Result<(), String> {
    // the library stays loaded for the life of the app (cores don't all unload cleanly)
    let lib: &'static libloading::Library = Box::leak(Box::new(
        unsafe { libloading::Library::new(&spec.core) }.map_err(|e| format!("Couldn't load the core: {e}"))?,
    ));
    macro_rules! sym {
        ($n:literal, $t:ty) => {
            unsafe { lib.get::<$t>($n) }.map_err(|e| format!("The core has no {}: {e}", String::from_utf8_lossy($n)))?
        };
    }
    let api_version = sym!(b"retro_api_version", unsafe extern "C" fn() -> c_uint);
    if unsafe { api_version() } != API_VERSION {
        return Err("The core uses another libretro version".into());
    }
    let set_env = sym!(b"retro_set_environment", unsafe extern "C" fn(environment_t));
    let set_video = sym!(b"retro_set_video_refresh", unsafe extern "C" fn(video_refresh_t));
    let set_sample = sym!(b"retro_set_audio_sample", unsafe extern "C" fn(audio_sample_t));
    let set_batch = sym!(b"retro_set_audio_sample_batch", unsafe extern "C" fn(audio_sample_batch_t));
    let set_poll = sym!(b"retro_set_input_poll", unsafe extern "C" fn(input_poll_t));
    let set_state = sym!(b"retro_set_input_state", unsafe extern "C" fn(input_state_t));
    let init = sym!(b"retro_init", unsafe extern "C" fn());
    let get_system_info = sym!(b"retro_get_system_info", unsafe extern "C" fn(*mut retro_system_info));
    let get_av_info = sym!(b"retro_get_system_av_info", unsafe extern "C" fn(*mut retro_system_av_info));
    let load_game = sym!(b"retro_load_game", unsafe extern "C" fn(*const retro_game_info) -> bool);
    let core = Core {
        _lib: lib,
        run: sym!(b"retro_run", unsafe extern "C" fn()),
        unload_game: sym!(b"retro_unload_game", unsafe extern "C" fn()),
        deinit: sym!(b"retro_deinit", unsafe extern "C" fn()),
        get_memory_data: sym!(b"retro_get_memory_data", unsafe extern "C" fn(c_uint) -> *mut c_void),
        get_memory_size: sym!(b"retro_get_memory_size", unsafe extern "C" fn(c_uint) -> usize),
        reset: sym!(b"retro_reset", unsafe extern "C" fn()),
        serialize_size: sym!(b"retro_serialize_size", unsafe extern "C" fn() -> usize),
        serialize: sym!(b"retro_serialize", unsafe extern "C" fn(*mut c_void, usize) -> bool),
        unserialize: sym!(b"retro_unserialize", unsafe extern "C" fn(*const c_void, usize) -> bool),
    };

    // a core that reads online play's inputs itself (the CPC's keyboard, cores/patches/cap32.py
    // part 2) is handed the input ring and the frame number, as the browser's RetroArch exports them
    if let Ok(hooks) = unsafe {
        lib.get::<unsafe extern "C" fn(unsafe extern "C" fn() -> *mut c_void, unsafe extern "C" fn() -> c_uint)>(b"retro_rcade_step_hooks")
    } {
        unsafe { hooks(step::hook_input_ptr, step::hook_frame) };
    }
    *KEY_CB.lock().unwrap() = None;

    let _ = std::fs::create_dir_all(&spec.save_dir);
    let _ = std::fs::create_dir_all(&spec.system_dir);
    let cstr = |p: &std::path::Path| CString::new(p.to_string_lossy().as_bytes()).unwrap_or_default();
    *SHARED.lock().unwrap() = Some(sh.clone());
    let audio = audio::Audio::open();
    *SOUND.lock().unwrap() = Some((audio.sink(), 44100.0));
    CTX.with(|c| {
        *c.borrow_mut() = Some(Ctx {
            sh: sh.clone(),
            pixfmt: PIXEL_0RGB1555,
            system_dir: cstr(&spec.system_dir),
            save_dir: cstr(&spec.save_dir),
            vars: HashMap::new(),
            overrides: spec.options.clone(),
            vars_changed: false,
            audio,
            sample_rate: 44100.0,
            aspect: 4.0 / 3.0,
            rotation: 0,
            vfs_taken: false,
            disks: None,
        })
    });

    // the core's name first (libretro allows asking before anything else): the app's own
    // options for it go in before the core lists its options, which it does as soon as it
    // gets the environment callback
    let mut si: retro_system_info = unsafe { std::mem::zeroed() };
    unsafe { get_system_info(&mut si) };
    let lib_name = unsafe { CStr::from_ptr(si.library_name) }.to_string_lossy().to_string();
    with(|c| {
        for (k, v) in default_options(&lib_name) {
            // (the app's: a value the page sends, its listed default, doesn't replace these)
            c.overrides.insert(k.to_string(), v.to_string());
        }
    });

    unsafe {
        set_env(env_cb);
        set_video(video_cb);
        set_sample(sample_cb);
        set_batch(batch_cb);
        set_poll(poll_cb);
        set_state(state_cb);
        init();
    }

    let name = unsafe { CStr::from_ptr(si.library_name) }.to_string_lossy().to_string();
    let exts = if si.valid_extensions.is_null() { String::new() } else { unsafe { CStr::from_ptr(si.valid_extensions) }.to_string_lossy().to_lowercase() };
    let rom = if spec.rom.is_dir() { pick_game(&spec.rom, &exts, &spec.system).ok_or("There's no game in that archive")? } else { spec.rom.clone() };
    *sh.rom.lock().unwrap() = Some(rom.clone());
    // a core that takes the game in memory, or reads files without our file interface:
    // the discs still downloading are fetched in full first
    // (some cores ask for the file interface but open discs with plain fopen all the same:
    // Opera's and Yabause's CHD reader, PPSSPP's disc reader)
    let core_file = spec.core.file_name().map(|n| n.to_string_lossy().to_lowercase()).unwrap_or_default();
    let bypasses = ["opera", "yabause", "ppsspp"].iter().any(|c| core_file.starts_with(c));
    if !with(|c| c.vfs_taken).unwrap_or(false) || bypasses {
        stream::fill_all_now()?;
    } else if !si.need_fullpath {
        if let Some(st) = stream::find(&rom) {
            st.fill_all()?;
        }
    }
    let rom_path = cstr(&rom);
    let data = if si.need_fullpath { Vec::new() } else { std::fs::read(&rom).map_err(|e| format!("Couldn't read the game: {e}"))? };
    let gi = retro_game_info {
        path: rom_path.as_ptr(),
        data: if data.is_empty() { std::ptr::null() } else { data.as_ptr() as *const c_void },
        size: data.len(),
        meta: std::ptr::null(),
    };
    // (a link game's second cartridge, from its archive the same way)
    let link_rom = spec.link_rom.as_ref().map(|r| if r.is_dir() { pick_game(r, &exts, &spec.system).unwrap_or_else(|| r.clone()) } else { r.clone() });
    netplay_marker(spec.netplay, link_rom.as_deref(), &spec.save_dir);
    if !unsafe { load_game(&gi) } {
        unsafe { (core.deinit)() };
        hw::end();
        return Err(format!("{name} couldn't start this game"));
    }
    let mut av: retro_system_av_info = Default::default();
    unsafe { get_av_info(&mut av) };
    apply_av(&av);
    if hw::active() {
        hw::start(av.geometry.max_width, av.geometry.max_height);
    }
    // a standard controller in each port, as RetroArch announces: only for the desktop-only
    // cores that need it (Flycast plugs its pads and memory cards (VMUs) in only when told;
    // Dolphin's GameCube games ask for "a suitable Controller in Controller Socket 1" without,
    // and on the Wii a pad in a port is its Wii Remote; PCSX2 leaves a port it wasn't told
    // about empty, so a PS2 game saw no controller).
    // The browser player never announces any, and some cores change with it (the Atari 5200's
    // turns on its on-screen keypad, and keeps two ports), so the others keep the browser's way.
    let announce = matches!(name.as_str(), "Flycast" | "dolphin-emu" | "ParaLLEl PS2");
    if let (true, Ok(set_port)) = (announce, unsafe { lib.get::<unsafe extern "C" fn(c_uint, c_uint)>(b"retro_set_controller_port_device") }) {
        // (the PS2 has two: PCSX2 takes a third and fourth as a multitap plugged in)
        let ports = if name == "ParaLLEl PS2" { 2 } else { 4 };
        for port in 0..ports {
            unsafe { set_port(port, DEVICE_JOYPAD) };
        }
    }
    crate::config::log(&format!("engine: {name} running {} at {:.2} fps, {} Hz", rom.display(), av.timing.fps, av.timing.sample_rate));

    // the game's battery save
    let srm = spec.save_dir.join(spec.rom.with_extension("srm").file_name().unwrap());
    load_sram(&core, &srm);

    let mut frame_time = frame_time_of(av.timing.fps).unwrap_or(Duration::from_secs_f64(1.0 / 60.0));
    let mut next = Instant::now();
    let mut count = 0u32;
    let mut since = Instant::now();
    let mut run_time = Duration::ZERO;
    // (where a slow stretch's time went: page commands, paused, netplay steps, rewind, the longest frame)
    let (mut cmd_time, mut paused_time, mut step_time, mut rw_time, mut longest) = (Duration::ZERO, Duration::ZERO, Duration::ZERO, Duration::ZERO, Duration::ZERO);
    let mut cmd_names: Vec<&'static str> = Vec::new();
    let mut slow_logged = Instant::now();
    let mut odd_logged = false;
    // (a state's size, as the core says: none, no rewind; 64 MB of history at most)
    let mut rewind = (spec.rewind && unsafe { (core.serialize_size)() } > 0).then(|| rewind::Rewind::new(64 << 20));
    let mut step = step::Step::new();
    while !sh.quit.load(Ordering::SeqCst) {
        let t_loop = Instant::now();
        let cmds: Vec<_> = std::mem::take(&mut *sh.cmds.lock().unwrap());
        for (c, tx) in cmds {
            let t_c = Instant::now();
            let cname = c.name();
            let r = match c {
                Cmd::Step { ops, ring, body } => {
                    let r = step.batch(&core, sh, &ops, &ring, &body);
                    sh.stepping.store(step.on(), Ordering::SeqCst);
                    Reply::Bytes(r)
                }
                c => command(&core, &srm, c),
            };
            let _ = tx.send(r);
            let dt = t_c.elapsed();
            cmd_time += dt;
            if dt > Duration::from_millis(30) && !cmd_names.contains(&cname) {
                cmd_names.push(cname);
            }
        }
        if !sh.paused.load(Ordering::SeqCst) {
            deliver_keys(sh);
        }
        // netplay: frames run only when the page grants them (in its batches, above)
        if step.on() {
            std::thread::sleep(Duration::from_micros(250));
            next = Instant::now();
            step_time += t_loop.elapsed();
            continue;
        }
        if sh.paused.load(Ordering::SeqCst) {
            std::thread::sleep(Duration::from_millis(5));
            next = Instant::now();
            paused_time += t_loop.elapsed();
            continue;
        }
        let t_rw = Instant::now();
        if let Some(rw) = rewind.as_mut() {
            rw.granularity = sh.rewind_granularity.load(Ordering::Relaxed).max(1);
            if sh.rewinding.load(Ordering::Relaxed) {
                if let Some(st) = rw.step_back() {
                    unsafe { (core.unserialize)(st.as_ptr() as *const c_void, st.len()) };
                }
            } else if rw.due() {
                let n = unsafe { (core.serialize_size)() };
                let mut buf = vec![0u8; n];
                if n > 0 && unsafe { (core.serialize)(buf.as_mut_ptr() as *mut c_void, n) } {
                    rw.push(buf);
                }
            }
        }
        rw_time += t_rw.elapsed();
        netpacket::tick(); // (LAN Play: what the other consoles sent)
        let t_run = Instant::now();
        {
            let _st = stage::at(stage::RUN, 0);
            unsafe { call_core(*core.run) };
        }
        hw::pump();
        run_time += t_run.elapsed();
        sh.frames.fetch_add(1, Ordering::Relaxed);
        count += 1;
        if since.elapsed() >= Duration::from_secs(2) {
            let fps = count as f64 / since.elapsed().as_secs_f64();
            *sh.fps.lock().unwrap() = fps;
            // behind (not fast-forwarding): where the time went, in the log, at most every 10 s
            let want = 1.0 / frame_time.as_secs_f64();
            if fps < want * 0.95 && *sh.speed.lock().unwrap() == 1.0 && slow_logged.elapsed() > Duration::from_secs(10) {
                slow_logged = Instant::now();
                let (reads, read_time) = hw::take_read_time();
                let ms = |d: Duration| d.as_secs_f64() * 1000.0;
                crate::config::log(&format!(
                    "engine: {fps:.1} of {want:.1} fps: the core took {:.1} ms a frame{}; in {:.1} s: paused {:.0} ms, netplay steps {:.0} ms, page commands {:.0} ms{}, rewind {:.0} ms, longest frame {:.0} ms",
                    run_time.as_secs_f64() * 1000.0 / count as f64,
                    if reads > 0 { format!(" (reading the picture back {:.2} ms of it)", read_time.as_secs_f64() * 1000.0 / reads as f64) } else { String::new() },
                    since.elapsed().as_secs_f64(), ms(paused_time), ms(step_time), ms(cmd_time),
                    if cmd_names.is_empty() { String::new() } else { format!(" (slow: {})", cmd_names.join(", ")) },
                    ms(rw_time), ms(longest)
                ));
            }
            (cmd_time, paused_time, step_time, rw_time, longest) = (Duration::ZERO, Duration::ZERO, Duration::ZERO, Duration::ZERO, Duration::ZERO);
            cmd_names.clear();
            hw::take_read_time();
            run_time = Duration::ZERO;
            count = 0;
            since = Instant::now();
        }
        if let Some(fps) = with(|c| std::mem::take(&mut c.vars_changed)).filter(|v| *v).and(Some(())) {
            let _ = fps;
            unsafe { get_av_info(&mut av) };
            // (a core can answer nonsense while it changes modes: the time stays as it was)
            if let Some(t) = frame_time_of(av.timing.fps) {
                frame_time = t;
            }
        }
        // fast-forward: a shorter wait (0: none at all)
        let speed = *sh.speed.lock().unwrap();
        if speed <= 0.0 {
            next = Instant::now();
            continue;
        }
        // the next frame at its time: sleep most of the wait, then spin the last bit
        let wait = frame_time.as_secs_f64() / speed.max(0.1) as f64;
        let wait = if wait.is_finite() && wait > 0.0 && wait < 1.0 {
            wait
        } else {
            if !odd_logged {
                odd_logged = true;
                crate::config::log(&format!("engine: an odd frame time ({frame_time:?} at speed {speed}, fps {}): using 1/60 s", av.timing.fps));
            }
            1.0 / 60.0
        };
        next += Duration::from_secs_f64(wait);
        let now = Instant::now();
        if next > now {
            let wait = next - now;
            if netpacket::active() {
                // (LAN Play: a client stops waiting when the host's packets come: netpacket::client_woken)
                while Instant::now() < next {
                    if netpacket::client_woken() {
                        next = Instant::now();
                        break;
                    }
                    std::thread::sleep(Duration::from_micros(200));
                }
            } else {
                if wait > Duration::from_millis(2) {
                    std::thread::sleep(wait - Duration::from_millis(1));
                }
                while Instant::now() < next {
                    std::hint::spin_loop();
                }
            }
        } else if now - next > frame_time * 4 {
            next = now; // far behind (a hitch): don't race to catch up
        }
        longest = longest.max(t_loop.elapsed());
    }
    save_sram(&core, &srm);
    netpacket::end();
    hw::stop_before_unload();
    unsafe {
        (core.unload_game)();
        (core.deinit)();
    }
    hw::end();
    CTX.with(|c| *c.borrow_mut() = None);
    *SHARED.lock().unwrap() = None;
    *SOUND.lock().unwrap() = None;
    crate::config::log(&format!("engine: the core sent {} frames of sound", SOUND_FRAMES.swap(0, Ordering::Relaxed)));
    crate::config::log(&format!("engine: stopped"));
    Ok(())
}

fn command(core: &Core, _srm: &std::path::Path, c: Cmd) -> Reply {
    unsafe {
        match c {
            Cmd::Serialize => {
                let n = (core.serialize_size)();
                if n == 0 {
                    return Reply::Err("This core doesn't support save states".into());
                }
                let mut buf = vec![0u8; n];
                if (core.serialize)(buf.as_mut_ptr() as *mut c_void, n) {
                    Reply::Bytes(buf)
                } else {
                    Reply::Err("The core couldn't save its state".into())
                }
            }
            Cmd::Unserialize(data) => {
                if (core.unserialize)(data.as_ptr() as *const c_void, data.len()) {
                    Reply::Ok
                } else {
                    Reply::Err("The core couldn't load that state".into())
                }
            }
            Cmd::Reset => {
                (core.reset)();
                Reply::Ok
            }
            Cmd::SetOption(k, v) => {
                with(|c| {
                    c.vars.insert(k.clone(), CString::new(v.clone()).unwrap_or_default());
                    c.overrides.insert(k, v);
                    c.vars_changed = true;
                });
                Reply::Ok
            }
            Cmd::Discs => {
                let d = with(|c| c.disks).flatten();
                let (n, i) = match d {
                    Some(d) => (d.get_num_images.map(|f| f()).unwrap_or(0), d.get_image_index.map(|f| f()).unwrap_or(0)),
                    None => (0, 0),
                };
                let mut b = n.to_le_bytes().to_vec();
                b.extend(i.to_le_bytes());
                Reply::Bytes(b)
            }
            Cmd::SetDisc(i) => match with(|c| c.disks).flatten() {
                Some(DiskControl { set_eject_state: Some(eject), set_image_index: Some(set), .. }) => {
                    // as RetroArch's disk control does: open, change, close
                    eject(true);
                    let ok = set(i);
                    eject(false);
                    if ok { Reply::Ok } else { Reply::Err("The game has no such disc".into()) }
                }
                _ => Reply::Err("This game has one disc".into()),
            },
            Cmd::Step { .. } => Reply::Err("(handled by the loop)".into()),
            Cmd::SaveRam => {
                let n = (core.get_memory_size)(MEMORY_SAVE_RAM);
                let p = (core.get_memory_data)(MEMORY_SAVE_RAM) as *const u8;
                if p.is_null() || n == 0 {
                    // a core that keeps its saves in files of its own (Flycast's memory card,
                    // Dolphin's card folder and Wii save data)
                    Reply::Bytes(_srm.parent().and_then(file_save).unwrap_or_default())
                } else {
                    Reply::Bytes(desmume_footer::back(_srm.parent(), std::slice::from_raw_parts(p, n).to_vec()))
                }
            }
        }
    }
}

// ---- saves kept as files by the core (Flycast: the memory card in port A, "<disc id>.A1.bin")

/// The memory card file in a game's save folder (the newest, if there are several).
fn card_file(dir: &std::path::Path) -> Option<std::path::PathBuf> {
    std::fs::read_dir(dir)
        .ok()?
        .flatten()
        .filter(|e| e.file_name().to_string_lossy().ends_with(".A1.bin"))
        .max_by_key(|e| e.metadata().and_then(|m| m.modified()).ok())
        .map(|e| e.path())
}

/// A save kept as files by the core, as one blob: Flycast's card file, or Dolphin's saves
/// packed (see dolphin_saves).
fn file_save(dir: &std::path::Path) -> Option<Vec<u8>> {
    if dir.join(psp_saves::SAVEDATA).is_dir() {
        return psp_saves::pack(dir);
    }
    if dir.join("User").is_dir() {
        return dolphin_saves::pack(&dir.join("User"));
    }
    if let Some(f) = ps2_card(dir) {
        return ps2_pack(&std::fs::read(f).ok()?);
    }
    card_file(dir).and_then(|f| std::fs::read(f).ok())
}

/// PCSX2's memory card for the game (per game: "<content>.ps2" in its save folder).
fn ps2_card(dir: &std::path::Path) -> Option<std::path::PathBuf> {
    std::fs::read_dir(dir)
        .ok()?
        .flatten()
        .filter(|e| e.file_name().to_string_lossy().ends_with(".ps2"))
        .max_by_key(|e| e.metadata().and_then(|m| m.modified()).ok())
        .map(|e| e.path())
}

/// A PS2 card is 8 MB, nearly all of it empty blocks: it's kept and sent gzipped (about
/// 100 KB with a few saves on it). Gzip's header carries no date here, so the same card
/// is the same bytes, and the page uploads it only when it changes.
fn ps2_pack(card: &[u8]) -> Option<Vec<u8>> {
    use std::io::Write;
    let mut z = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::fast());
    z.write_all(card).ok()?;
    z.finish().ok()
}

fn ps2_unpack(data: &[u8]) -> std::io::Result<Vec<u8>> {
    use std::io::Read;
    if !data.starts_with(&[0x1f, 0x8b, 0x08]) {
        return Ok(data.to_vec()); // (a card as it is)
    }
    let mut out = Vec::new();
    flate2::read::GzDecoder::new(data).read_to_end(&mut out)?;
    Ok(out)
}

/// PPSSPP's saves: folders on its memory stick (<save folder>/PPSSPP/PSP/SAVEDATA/<disc id>...),
/// packed exactly as the browser's player packs them (frontend/src/player/memstick.js):
/// "RCPK1\n", u32 LE length of a JSON list of [path, size], then the files' bytes; paths
/// relative to the save folder. The save folder is the game's own, so every save folder on
/// it is this game's.
mod psp_saves {
    use std::path::{Path, PathBuf};
    pub const SAVEDATA: &str = "PPSSPP/PSP/SAVEDATA";
    const MAGIC: &[u8] = b"RCPK1\n";

    fn walk(root: &Path, rel: &str, out: &mut Vec<(String, PathBuf)>) {
        let Ok(rd) = std::fs::read_dir(root.join(rel)) else { return };
        let mut names: Vec<String> = rd.flatten().map(|e| e.file_name().to_string_lossy().to_string()).collect();
        names.sort(); // (JS sorts by UTF-16 code units; save names are ASCII)
        for n in names {
            let p = format!("{rel}/{n}");
            let full = root.join(&p);
            if full.is_dir() {
                walk(root, &p, out);
            } else {
                out.push((p, full));
            }
        }
    }

    pub fn pack(root: &Path) -> Option<Vec<u8>> {
        let mut dirs: Vec<String> = std::fs::read_dir(root.join(SAVEDATA)).ok()?.flatten()
            .filter(|e| e.path().is_dir())
            .map(|e| e.file_name().to_string_lossy().to_string())
            .filter(|d| !d.ends_with(".rcpack"))
            .collect();
        dirs.sort();
        let mut files = vec![];
        for d in dirs {
            walk(root, &format!("{SAVEDATA}/{d}"), &mut files);
        }
        if files.is_empty() {
            return None;
        }
        let blobs: Vec<Vec<u8>> = files.iter().map(|(_, p)| std::fs::read(p)).collect::<Result<_, _>>().ok()?;
        let list: Vec<serde_json::Value> = files.iter().zip(&blobs).map(|((r, _), b)| serde_json::json!([r, b.len()])).collect();
        let head = serde_json::to_vec(&list).ok()?;
        let mut out = MAGIC.to_vec();
        out.extend_from_slice(&(head.len() as u32).to_le_bytes());
        out.extend_from_slice(&head);
        for b in blobs {
            out.extend_from_slice(&b);
        }
        Some(out)
    }

    pub fn unpack(root: &Path, data: &[u8]) -> std::io::Result<()> {
        let bad = || std::io::Error::other("not a packed PSP save");
        if data.len() < MAGIC.len() + 4 || &data[..MAGIC.len()] != MAGIC {
            return Err(bad());
        }
        let n = u32::from_le_bytes(data[MAGIC.len()..MAGIC.len() + 4].try_into().unwrap()) as usize;
        let mut o = MAGIC.len() + 4;
        let list: Vec<(String, usize)> = serde_json::from_slice(data.get(o..o + n).ok_or_else(bad)?).map_err(|_| bad())?;
        o += n;
        // the server's saves replace the ones here
        let _ = std::fs::remove_dir_all(root.join(SAVEDATA));
        for (p, size) in list {
            let body = data.get(o..o + size).ok_or_else(bad)?;
            o += size;
            if !p.starts_with(&format!("{SAVEDATA}/")) || p.split('/').any(|x| x == ".." || x.is_empty()) {
                continue;
            }
            let dest = root.join(&p);
            if let Some(d) = dest.parent() {
                std::fs::create_dir_all(d)?;
            }
            std::fs::write(dest, body)?;
        }
        Ok(())
    }

    #[cfg(test)]
    mod tests {
        #[test]
        fn roundtrip() {
            let t = std::env::temp_dir().join(format!("rcade-psp-{}", std::process::id()));
            let _ = std::fs::remove_dir_all(&t);
            let d = t.join(super::SAVEDATA).join("ULUS10105DATA00");
            std::fs::create_dir_all(&d).unwrap();
            std::fs::write(d.join("PARAM.SFO"), b"sfo").unwrap();
            std::fs::write(d.join("DATA.BIN"), vec![9u8; 3000]).unwrap();
            let a = super::pack(&t).unwrap();
            assert!(a.starts_with(b"RCPK1\n"));
            // the head is the browser's: [["PPSSPP/PSP/SAVEDATA/ULUS10105DATA00/DATA.BIN",3000],[...PARAM.SFO",3]]
            let n = u32::from_le_bytes(a[6..10].try_into().unwrap()) as usize;
            assert_eq!(std::str::from_utf8(&a[10..10 + n]).unwrap(),
                r#"[["PPSSPP/PSP/SAVEDATA/ULUS10105DATA00/DATA.BIN",3000],["PPSSPP/PSP/SAVEDATA/ULUS10105DATA00/PARAM.SFO",3]]"#);
            let u = t.join("u");
            super::unpack(&u, &a).unwrap();
            assert_eq!(super::pack(&u).unwrap(), a);
            let _ = std::fs::remove_dir_all(&t);
        }
    }
}

/// Dolphin's saves: the GameCube memory card (a folder of .gci files, one per save: the
/// default "GCI folder" card, under User/GC/<region>/Card A|B) and Wii save data
/// (User/Wii/title/...), packed into one zip with fixed dates and a fixed order, so the
/// same saves are the same bytes (the page only uploads when they change). Each game has
/// its own User folder, so these are that game's saves only.
mod dolphin_saves {
    use std::io::{Read, Write};
    use std::path::{Path, PathBuf};

    fn wanted(rel: &str) -> bool {
        (rel.starts_with("GC/") && rel.to_ascii_lowercase().ends_with(".gci")) || rel.starts_with("Wii/title/")
    }

    fn walk(root: &Path, dir: &Path, out: &mut Vec<(String, PathBuf)>) {
        let Ok(rd) = std::fs::read_dir(dir) else { return };
        for e in rd.flatten() {
            let p = e.path();
            if p.is_dir() {
                walk(root, &p, out);
            } else if let Ok(rel) = p.strip_prefix(root) {
                let rel = rel.to_string_lossy().replace('\\', "/");
                if wanted(&rel) {
                    out.push((rel, p));
                }
            }
        }
    }

    /// The saves under `user` as a zip; None when there are none.
    pub fn pack(user: &Path) -> Option<Vec<u8>> {
        let mut files = vec![];
        walk(user, user, &mut files);
        if files.is_empty() {
            return None;
        }
        files.sort();
        let mut z = zip::ZipWriter::new(std::io::Cursor::new(Vec::new()));
        let opts = zip::write::SimpleFileOptions::default()
            .compression_method(zip::CompressionMethod::Deflated)
            .last_modified_time(zip::DateTime::default());
        for (rel, p) in files {
            let data = std::fs::read(&p).ok()?;
            z.start_file(rel, opts).ok()?;
            z.write_all(&data).ok()?;
        }
        Some(z.finish().ok()?.into_inner())
    }

    /// The server's saves in place of the ones here (a zip from pack).
    pub fn unpack(user: &Path, data: &[u8]) -> std::io::Result<()> {
        let mut z = zip::ZipArchive::new(std::io::Cursor::new(data)).map_err(std::io::Error::other)?;
        let mut old = vec![];
        walk(user, user, &mut old);
        for (_, p) in old {
            std::fs::remove_file(p)?;
        }
        for i in 0..z.len() {
            let mut f = z.by_index(i).map_err(std::io::Error::other)?;
            let Some(rel) = f.enclosed_name() else { continue };
            if !wanted(&rel.to_string_lossy().replace('\\', "/")) {
                continue;
            }
            let dest = user.join(rel);
            if let Some(d) = dest.parent() {
                std::fs::create_dir_all(d)?;
            }
            let mut buf = vec![];
            f.read_to_end(&mut buf)?;
            std::fs::write(dest, buf)?;
        }
        Ok(())
    }
}

/// Put the server's save where the core reads it: the battery save (`<game>.srm`), or for
/// Flycast the memory card. Flycast names its card after the disc's id, which isn't known
/// before it starts; a card named after the game file is one it takes and renames (its
/// older naming), so the cards here go and the server's goes in under that name.
pub fn place_save(core: &std::path::Path, save_dir: &std::path::Path, stem: &str, data: &[u8]) -> std::io::Result<()> {
    let core_name = core.file_name().map(|n| n.to_string_lossy().to_lowercase()).unwrap_or_default();
    if !core_name.starts_with("melondsds") {
        let _ = std::fs::remove_file(save_dir.join(".desmume_footer")); // (only melonDS DS's)
    }
    if core_name.starts_with("dolphin") {
        return dolphin_saves::unpack(&save_dir.join("User"), data);
    }
    if core_name.starts_with("ppsspp") {
        return psp_saves::unpack(save_dir, data);
    }
    if core_name.starts_with("pcsx2") {
        while let Some(old) = ps2_card(save_dir) {
            std::fs::remove_file(old)?;
        }
        return std::fs::write(save_dir.join(format!("{stem}.ps2")), ps2_unpack(data)?);
    }
    if core_name.starts_with("flycast") {
        while let Some(old) = card_file(save_dir) {
            std::fs::remove_file(old)?;
        }
        return std::fs::write(save_dir.join(format!("{stem}.A1.bin")), data);
    }
    if core_name.starts_with("melondsds") {
        return desmume_footer::place(save_dir, stem, data);
    }
    std::fs::write(save_dir.join(format!("{stem}.srm")), data)
}

/// DS saves are DeSmuME's everywhere else (the browser's core and the app's own): the card's
/// bytes and a footer after them. melonDS DS (LAN Play) keeps just the bytes; the footer waits
/// beside them and goes back on when the save goes back, so DeSmuME reads it as before.
mod desmume_footer {
    use std::path::Path;
    const SIGN: &[u8] = b"|-DESMUME SAVE-|";
    const LEN: usize = 122;
    const FILE: &str = ".desmume_footer";

    pub fn place(save_dir: &Path, stem: &str, data: &[u8]) -> std::io::Result<()> {
        let keep = save_dir.join(FILE);
        if data.len() > LEN && data.ends_with(SIGN) {
            let raw = &data[..data.len() - LEN];
            let mut f = (raw.len() as u64).to_le_bytes().to_vec();
            f.extend_from_slice(&data[raw.len()..]);
            std::fs::write(&keep, f)?;
            return std::fs::write(save_dir.join(format!("{stem}.srm")), raw);
        }
        let _ = std::fs::remove_file(&keep);
        std::fs::write(save_dir.join(format!("{stem}.srm")), data)
    }

    /// The card's bytes as the server keeps them (with the footer, when one came with them).
    pub fn back(save_dir: Option<&Path>, mut raw: Vec<u8>) -> Vec<u8> {
        if let Some(f) = save_dir.and_then(|d| std::fs::read(d.join(FILE)).ok()) {
            if f.len() == 8 + LEN && u64::from_le_bytes(f[..8].try_into().unwrap()) as usize == raw.len() {
                raw.extend_from_slice(&f[8..]);
            }
        }
        raw
    }
}

/// The patched cores learn they're in an online game from a marker file the browser's page
/// writes (/rcade_netplay); their native builds open the file RCADE_NETPLAY names instead
/// (cores/build_native.sh). Set (or cleared) right before the core loads its game, which is
/// when they look.
fn netplay_marker(on: bool, link_rom: Option<&std::path::Path>, save_dir: &std::path::Path) {
    let f = save_dir.join(".rcade_netplay");
    let on = on && std::fs::write(&f, b"1").is_ok();
    set_core_env("RCADE_NETPLAY", on.then_some(f.as_path()));
    // a link cable: the other game's file and a start time for the cartridge clocks (as the
    // browser's page writes /rcade_link: ejs.js)
    let lf = save_dir.join(".rcade_link");
    let link = link_rom.filter(|rom| {
        let secs = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
        std::fs::write(&lf, format!("{}\n{secs}\n", rom.display())).is_ok()
    });
    set_core_env("RCADE_LINK", link.map(|_| lf.as_path()));
}

/// An environment variable the cores read (getenv), set or cleared before the game loads.
fn set_core_env(name: &str, value: Option<&std::path::Path>) {
    match value {
        Some(v) => std::env::set_var(name, v),
        None => std::env::remove_var(name),
    }
    // Windows: the cores read it through the shared C runtime (ucrtbase.dll), which keeps its
    // own copy of the environment, made when it started; set it there too
    #[cfg(windows)]
    unsafe {
        type PutEnv = unsafe extern "C" fn(*const std::ffi::c_char, *const std::ffi::c_char) -> i32;
        if let Ok(lib) = libloading::Library::new("ucrtbase.dll") {
            if let Ok(put) = lib.get::<PutEnv>(b"_putenv_s") {
                let n = CString::new(name).unwrap_or_default();
                let v = value.and_then(|v| CString::new(v.to_string_lossy().as_bytes()).ok()).unwrap_or_default();
                put(n.as_ptr(), v.as_ptr());
            }
            std::mem::forget(lib); // (it stays loaded anyway: the cores use it)
        }
    }
}

/// Call into the core, keeping every register the platform says a call must keep.
///
/// Windows x64 makes XMM6-XMM15 (and RBX, RSI, RDI, R12-R15) the callee's to keep; code a
/// core generates while running (PCSX-ReARMed's Lightrec on x86-64) doesn't always, and the
/// engine's own numbers kept there by the optimizer came back as garbage (a frame time that
/// couldn't convert, a speed of 6e-24 fps). So retro_run goes through this: the registers
/// are saved and restored here, around the call.
#[cfg(all(windows, target_arch = "x86_64"))]
unsafe fn call_core(f: unsafe extern "C" fn()) {
    unsafe {
        std::arch::asm!(
            "push rbp",
            "push rbx",
            "push rsi",
            "push rdi",
            "push r12",
            "push r13",
            "push r14",
            "push r15",
            "mov rbp, rsp",
            "and rsp, -16",
            "sub rsp, 32", // (the four-register home area a Windows call gets)
            "call {f}",
            "mov rsp, rbp",
            "pop r15",
            "pop r14",
            "pop r13",
            "pop r12",
            "pop rdi",
            "pop rsi",
            "pop rbx",
            "pop rbp",
            f = in(reg) f,
            clobber_abi("C"),
            out("xmm6") _, out("xmm7") _, out("xmm8") _, out("xmm9") _, out("xmm10") _,
            out("xmm11") _, out("xmm12") _, out("xmm13") _, out("xmm14") _, out("xmm15") _,
        );
    }
}

#[cfg(not(all(windows, target_arch = "x86_64")))]
unsafe fn call_core(f: unsafe extern "C" fn()) {
    unsafe { f() }
}

/// The time a frame takes at `fps`, for a rate that makes sense.
fn frame_time_of(fps: f64) -> Option<Duration> {
    (fps.is_finite() && fps > 0.0).then(|| Duration::from_secs_f64(1.0 / fps.clamp(10.0, 240.0)))
}

/// Core options the app always sets: where saves live is the app's to decide.
fn default_options(core: &str) -> &'static [(&'static str, &'static str)] {
    match core {
        // each game its own memory card, kept with its saves (not one card shared by all)
        // (its libretro options keep the name of the emulator it came from: "reicast_")
        "Flycast" => &[("reicast_per_content_vmus", "VMU A1")],
        // (PCSX2: "<content>.ps2" in the game's save folder)
        "ParaLLEl PS2" => &[("pcsx2_shared_memory_cards", "disabled")],
        _ => &[],
    }
}

fn apply_av(av: &retro_system_av_info) {
    set_sound_rate(av.timing.sample_rate);
    with(|c| {
        c.sample_rate = av.timing.sample_rate;
        let g = av.geometry;
        c.aspect = if g.aspect_ratio > 0.0 { g.aspect_ratio } else { g.base_width as f32 / g.base_height.max(1) as f32 };
    });
}

fn load_sram(core: &Core, path: &std::path::Path) {
    let Ok(data) = std::fs::read(path) else { return };
    unsafe {
        let n = (core.get_memory_size)(MEMORY_SAVE_RAM);
        let p = (core.get_memory_data)(MEMORY_SAVE_RAM) as *mut u8;
        if !p.is_null() && n > 0 {
            std::ptr::copy_nonoverlapping(data.as_ptr(), p, n.min(data.len()));
        }
    }
}

fn save_sram(core: &Core, path: &std::path::Path) {
    unsafe {
        let n = (core.get_memory_size)(MEMORY_SAVE_RAM);
        let p = (core.get_memory_data)(MEMORY_SAVE_RAM) as *const u8;
        if !p.is_null() && n > 0 {
            let _ = std::fs::write(path, std::slice::from_raw_parts(p, n));
        }
    }
}

// ------------------------------------------------------------------ callbacks

extern "C" {
    /// corelog.c: formats a core's printf-style message, then rcade_core_log_line
    fn rcade_core_log(level: c_uint, fmt: *const c_char, ...);
}

/// A core's log line (warnings and errors; all of them with RCADE_CORE_LOG=debug).
#[no_mangle]
pub extern "C" fn rcade_core_log_line(level: c_uint, msg: *const c_char) {
    static ALL: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    let all = *ALL.get_or_init(|| std::env::var("RCADE_CORE_LOG").is_ok_and(|v| v == "debug"));
    if (level >= 2 || all) && !msg.is_null() {
        let m = unsafe { CStr::from_ptr(msg) }.to_string_lossy();
        crate::config::log(&format!("core: {}", m.trim_end()));
    }
}

unsafe extern "C" fn perf_time_usec() -> i64 {
    static T0: std::sync::OnceLock<Instant> = std::sync::OnceLock::new();
    T0.get_or_init(Instant::now).elapsed().as_micros() as i64
}

unsafe extern "C" fn perf_counter() -> u64 {
    unsafe { perf_time_usec() as u64 * 1000 }
}

/// RETRO_SIMD_* flags for this processor
unsafe extern "C" fn perf_cpu_features() -> u64 {
    let mut f = 0u64;
    #[cfg(target_arch = "x86_64")]
    {
        let has = |b: bool, bit: u32| if b { 1u64 << bit } else { 0 };
        f |= has(true, 0) | has(true, 1) | has(true, 8) | has(true, 20); // SSE, SSE2, MMX, CMOV (every x86-64)
        f |= has(std::is_x86_feature_detected!("sse3"), 6);
        f |= has(std::is_x86_feature_detected!("ssse3"), 7);
        f |= has(std::is_x86_feature_detected!("sse4.1"), 10);
        f |= has(std::is_x86_feature_detected!("sse4.2"), 11);
        f |= has(std::is_x86_feature_detected!("avx"), 4);
        f |= has(std::is_x86_feature_detected!("avx2"), 12);
        f |= has(std::is_x86_feature_detected!("aes"), 15);
        f |= has(std::is_x86_feature_detected!("popcnt"), 18);
    }
    f
}

unsafe extern "C" fn perf_noop(_c: *mut retro_perf_counter) {}
unsafe extern "C" fn perf_log_noop() {}

unsafe extern "C" fn env_cb(cmd: c_uint, data: *mut c_void) -> bool {
    let _st = stage::at(stage::ENV, cmd);
    with(|c| unsafe { env(c, cmd, data) }).unwrap_or(false)
}

unsafe fn env(c: &mut Ctx, cmd: c_uint, data: *mut c_void) -> bool {
    unsafe {
        match cmd {
            ENV_GET_CAN_DUPE => {
                *(data as *mut bool) = true;
                true
            }
            ENV_GET_SYSTEM_DIRECTORY | ENV_GET_CORE_ASSETS_DIRECTORY => {
                *(data as *mut *const c_char) = c.system_dir.as_ptr();
                true
            }
            ENV_GET_SAVE_DIRECTORY => {
                *(data as *mut *const c_char) = c.save_dir.as_ptr();
                true
            }
            ENV_SET_PIXEL_FORMAT => {
                let f = *(data as *const c_uint);
                if f > PIXEL_RGB565 {
                    return false;
                }
                c.pixfmt = f;
                true
            }
            ENV_GET_VARIABLE => {
                let v = &mut *(data as *mut retro_variable);
                if v.key.is_null() {
                    return false;
                }
                let key = CStr::from_ptr(v.key).to_string_lossy();
                match c.vars.get(key.as_ref()) {
                    Some(val) => {
                        v.value = val.as_ptr();
                        true
                    }
                    None => false,
                }
            }
            ENV_SET_VARIABLES => {
                c.sh.options.lock().unwrap().clear();
                let mut p = data as *const retro_variable;
                while !p.is_null() && !(*p).key.is_null() {
                    let key = CStr::from_ptr((*p).key).to_string_lossy().to_string();
                    // "Description; first|second|third": the first is the default
                    let desc = if (*p).value.is_null() { String::new() } else { CStr::from_ptr((*p).value).to_string_lossy().to_string() };
                    let choices: Vec<&str> = desc.split_once(';').map(|x| x.1).unwrap_or("").trim().split('|').collect();
                    let mut val = c.overrides.get(&key).filter(|o| choices.contains(&o.as_str())).cloned().unwrap_or_else(|| choices[0].to_string());
                    // (debugging: RCADE_OPT_TEST="key=value,..." overrides a core's options)
                    if let Ok(t) = std::env::var("RCADE_OPT_TEST") {
                        for kv in t.split(',') {
                            if let Some((k, v)) = kv.split_once('=') {
                                if k == key {
                                    val = v.to_string();
                                }
                            }
                        }
                    }
                    let label = desc.split_once(';').map(|x| x.0.trim().to_string()).unwrap_or_default();
                    c.sh.options.lock().unwrap().push((key.clone(), label, choices.iter().map(|x| x.to_string()).collect()));
                    c.vars.insert(key, CString::new(val).unwrap_or_default());
                    p = p.add(1);
                }
                // (debugging a drift: RCADE_FP_DUMP=dir keeps the options the core got)
                if let Ok(dir) = std::env::var("RCADE_FP_DUMP") {
                    let list: Vec<String> = c.vars.iter().map(|(k, v)| format!("{k}={}", v.to_string_lossy())).collect();
                    let _ = std::fs::write(format!("{dir}/{}.options", std::process::id()), list.join("\n"));
                }
                true
            }
            ENV_SET_KEYBOARD_CALLBACK => {
                let k = &*(data as *const retro_keyboard_callback);
                *KEY_CB.lock().unwrap() = k.callback;
                true
            }
            ENV_GET_VARIABLE_UPDATE => {
                *(data as *mut bool) = std::mem::take(&mut c.vars_changed);
                true
            }
            ENV_GET_CORE_OPTIONS_VERSION => {
                // 0: the core describes its options with SET_VARIABLES
                *(data as *mut c_uint) = 0;
                true
            }
            ENV_SET_INPUT_DESCRIPTORS => {
                // (pad buttons only, the first of each port's pads; the list ends at a null name)
                let mut out = vec![];
                let mut d = data as *const retro_input_descriptor;
                while !d.is_null() && !(*d).description.is_null() && out.len() < 512 {
                    let x = &*d;
                    if x.device == 1 && x.index == 0 && x.port < 4 {
                        out.push((x.port, x.id, CStr::from_ptr(x.description).to_string_lossy().into_owned()));
                    }
                    d = d.add(1);
                }
                if let Some(sh) = current_shared() {
                    *sh.input_desc.lock().unwrap() = out;
                }
                true
            }
            ENV_SET_CONTROLLER_INFO | ENV_SET_PERFORMANCE_LEVEL | ENV_SET_CORE_OPTIONS_DISPLAY => true,
            ENV_GET_INPUT_BITMASKS => true,
            ENV_GET_DISK_CONTROL_INTERFACE_VERSION => {
                *(data as *mut c_uint) = 1;
                true
            }
            ENV_SET_DISK_CONTROL_INTERFACE | ENV_SET_DISK_CONTROL_EXT_INTERFACE => {
                // (the _ext form begins with the same five calls)
                c.disks = (data as *const DiskControl).as_ref().copied();
                true
            }
            ENV_GET_LANGUAGE => {
                *(data as *mut c_uint) = 0; // English
                true
            }
            ENV_GET_SAVESTATE_CONTEXT => {
                // rollback netplay while step mode saves or loads (as the browser's RetroArch)
                if !data.is_null() {
                    *(data as *mut i32) = if step::NETPLAY_CONTEXT.load(Ordering::SeqCst) { 3 } else { 0 };
                }
                true
            }
            ENV_GET_AUDIO_VIDEO_ENABLE => {
                *(data as *mut i32) = 3;
                true
            }
            ENV_SET_GEOMETRY => {
                let g = &*(data as *const retro_game_geometry);
                hw::grow(g.max_width, g.max_height);
                c.aspect = if g.aspect_ratio > 0.0 { g.aspect_ratio } else { g.base_width as f32 / g.base_height.max(1) as f32 };
                true
            }
            ENV_SET_SYSTEM_AV_INFO => {
                let av = &*(data as *const retro_system_av_info);
                c.sample_rate = av.timing.sample_rate;
                set_sound_rate(av.timing.sample_rate);
                hw::grow(av.geometry.max_width, av.geometry.max_height);
                let g = av.geometry;
                c.aspect = if g.aspect_ratio > 0.0 { g.aspect_ratio } else { g.base_width as f32 / g.base_height.max(1) as f32 };
                true
            }
            ENV_SET_MESSAGE => true,
            // files through our own interface, so a disc still downloading can be read (stream.rs)
            ENV_GET_VFS_INTERFACE => {
                let info = &mut *(data as *mut vfs::VfsInterfaceInfo);
                if info.required_interface_version > 4 || std::env::var("RCADE_NO_VFS").is_ok() {
                    return false;
                }
                info.required_interface_version = 4;
                info.iface = &vfs::VFS;
                c.vfs_taken = true;
                true
            }
            // drawing with the graphics card (hw.rs): OpenGL, a context of the engine's own
            ENV_GET_PREFERRED_HW_RENDER => {
                *(data as *mut c_uint) = hw::CONTEXT_OPENGL_CORE;
                true
            }
            ENV_SET_HW_RENDER => hw::set_hw_render(data as *mut hw::retro_hw_render_callback),
            ENV_SET_HW_SHARED_CONTEXT => true,
            ENV_SET_ROTATION => {
                c.rotation = *(data as *const c_uint) % 4;
                true
            }
            // Many cores keep whatever these fill in without checking the answer (RetroArch
            // always has them): answering "no" left them calling garbage.
            ENV_GET_LOG_INTERFACE => {
                (*(data as *mut retro_log_callback)).log = rcade_core_log;
                true
            }
            ENV_GET_PERF_INTERFACE => {
                *(data as *mut retro_perf_callback) = retro_perf_callback {
                    get_time_usec: perf_time_usec,
                    get_cpu_features: perf_cpu_features,
                    get_perf_counter: perf_counter,
                    perf_register: perf_noop,
                    perf_start: perf_noop,
                    perf_stop: perf_noop,
                    perf_log: perf_log_noop,
                };
                true
            }
            netpacket::ENV_SET_NETPACKET_INTERFACE => netpacket::set_interface(data),
            ENV_SHUTDOWN => {
                c.sh.stop();
                true
            }
            _ => false,
        }
    }
}

unsafe extern "C" fn video_cb(data: *const c_void, width: c_uint, height: c_uint, pitch: usize) {
    let _st = stage::at(stage::VIDEO, 0);
    if data.is_null() || width == 0 || height == 0 {
        return; // the same picture again
    }
    if data as usize == hw::HW_FRAME_BUFFER_VALID {
        // drawn with the graphics card: read it back (hw.rs)
        with(|c| {
            let mut f = c.sh.frame.lock().unwrap();
            if !hw::read_frame(width, height, &mut f.rgba) {
                return;
            }
            f.width = width;
            f.height = height;
            f.rotation = c.rotation;
            f.aspect = if c.rotation % 2 == 1 { 1.0 / c.aspect } else { c.aspect };
            f.seq += 1;
            c.sh.started.store(true, Ordering::SeqCst);
        });
        return;
    }
    with(|c| {
        let (w, h) = (width as usize, height as usize);
        let mut f = c.sh.frame.lock().unwrap();
        f.rgba.resize(w * h * 4, 0);
        let src = unsafe { std::slice::from_raw_parts(data as *const u8, pitch * h) };
        for y in 0..h {
            let row = &src[y * pitch..];
            let out = &mut f.rgba[y * w * 4..(y + 1) * w * 4];
            match c.pixfmt {
                PIXEL_XRGB8888 => {
                    for x in 0..w {
                        let (b, g, r) = (row[x * 4], row[x * 4 + 1], row[x * 4 + 2]);
                        out[x * 4..x * 4 + 4].copy_from_slice(&[r, g, b, 255]);
                    }
                }
                PIXEL_RGB565 => {
                    for x in 0..w {
                        let v = u16::from_le_bytes([row[x * 2], row[x * 2 + 1]]);
                        let (r, g, b) = ((v >> 11) & 31, (v >> 5) & 63, v & 31);
                        out[x * 4..x * 4 + 4].copy_from_slice(&[(r << 3 | r >> 2) as u8, (g << 2 | g >> 4) as u8, (b << 3 | b >> 2) as u8, 255]);
                    }
                }
                _ => {
                    for x in 0..w {
                        let v = u16::from_le_bytes([row[x * 2], row[x * 2 + 1]]);
                        let (r, g, b) = ((v >> 10) & 31, (v >> 5) & 31, v & 31);
                        out[x * 4..x * 4 + 4].copy_from_slice(&[(r << 3 | r >> 2) as u8, (g << 3 | g >> 2) as u8, (b << 3 | b >> 2) as u8, 255]);
                    }
                }
            }
        }
        f.width = width;
        f.height = height;
        f.rotation = c.rotation;
        f.aspect = if c.rotation % 2 == 1 { 1.0 / c.aspect } else { c.aspect };
        f.seq += 1;
        c.sh.started.store(true, Ordering::SeqCst);
    });
}

unsafe extern "C" fn sample_cb(left: i16, right: i16) {
    let _st = stage::at(stage::AUDIO, 1);
    play(&[left, right]);
}

/// Sound from the core, from whichever thread it calls on: the ring is shared (SOUND).
fn play(src: &[i16]) {
    let Some(sh) = current_shared() else { return };
    if *sh.speed.lock().unwrap() != 1.0 || sh.rewinding.load(Ordering::Relaxed) || step::MUTE.load(Ordering::Relaxed) {
        return; // fast-forward and rewind play no sound, nor a frame run again after a rollback
    }
    let vol = *sh.volume.lock().unwrap();
    let Some((sink, rate)) = SOUND.lock().unwrap().clone() else { return };
    SOUND_FRAMES.fetch_add(src.len() as u64 / 2, Ordering::Relaxed);
    if vol >= 0.999 {
        sink.push(src, rate);
    } else {
        let v: Vec<i16> = src.iter().map(|s| (*s as f32 * vol) as i16).collect();
        sink.push(&v, rate);
    }
}

/// Sound frames the core sent this game (logged when it stops: a silent core shows as 0)
static SOUND_FRAMES: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

/// Where the running game's sound goes, and the core's sample rate.
static SOUND: Mutex<Option<(audio::Sink, f64)>> = Mutex::new(None);

fn set_sound_rate(rate: f64) {
    if let Some(s) = SOUND.lock().unwrap().as_mut() {
        s.1 = rate;
    }
}

unsafe extern "C" fn batch_cb(data: *const i16, frames: usize) -> usize {
    let _st = stage::at(stage::AUDIO, frames as u32);
    if data.is_null() {
        return frames;
    }
    play(unsafe { std::slice::from_raw_parts(data, frames * 2) });
    frames
}

unsafe extern "C" fn poll_cb() {}

unsafe extern "C" fn state_cb(port: c_uint, device: c_uint, index: c_uint, id: c_uint) -> i16 {
    let _st = stage::at(stage::INPUT, id);
    if port >= 4 {
        return 0;
    }
    // the keyboard is the computer's own (not one of the players' pads), online too, as in
    // the browser (the CPC's netplay sends its keys itself: cores/patches/cap32.py part 2)
    if (device & 0xff) == DEVICE_KEYBOARD {
        return current_shared().map(|sh| sh.keys.lock().unwrap().held(id) as i16).unwrap_or(0);
    }
    if let Some(v) = step::input(port as usize, device, index, id) {
        return v; // netplay: the frame's inputs, from the page's netcode
    }
    if (device & 0xff) == DEVICE_ANALOG {
        if index > 1 || id > 1 {
            return 0;
        }
        return current_shared()
            .map(|sh| {
                let k = (index * 2 + id) as usize;
                let n = sh.native_analog.lock().unwrap()[port as usize][k];
                if n != 0 { n } else { sh.analog.lock().unwrap()[port as usize][k] }
            })
            .unwrap_or(0);
    }
    if (device & 0xff) != DEVICE_JOYPAD {
        return 0;
    }
    let Some(sh) = current_shared() else { return 0 };
    let held = sh.input.lock().unwrap()[port as usize] | sh.native.lock().unwrap()[port as usize];
    if id == DEVICE_ID_JOYPAD_MASK {
        held as i16
    } else if id < 16 {
        ((held >> id) & 1) as i16
    } else {
        0
    }
}

/// The running game's shared state, for callbacks a core makes from threads of its own
/// (Dolphin reads the controllers on its emulation thread): the engine thread's Ctx is
/// thread-local, so those calls found none and saw nothing pressed.
static SHARED: Mutex<Option<Arc<Shared>>> = Mutex::new(None);

fn current_shared() -> Option<Arc<Shared>> {
    SHARED.lock().unwrap().clone()
}



/// The file to load from an unpacked archive, by the browser player's rules (EmulatorJS
/// downloadRom): the first file the core takes; a disc image (iso, cso, chd, elf) if the core
/// takes those; else a cue sheet if it takes those (PlayStation: an m3u first; others: cue or ccd
/// first); else the first file.
pub fn pick_game(dir: &std::path::Path, valid: &str, system: &str) -> Option<std::path::PathBuf> {
    fn walk(d: &std::path::Path, out: &mut Vec<std::path::PathBuf>) {
        let Ok(rd) = std::fs::read_dir(d) else { return };
        let mut v: Vec<_> = rd.flatten().map(|e| e.path()).collect();
        v.sort();
        for p in v {
            if p.is_dir() {
                walk(&p, out);
            } else if !p.file_name().and_then(|n| n.to_str()).unwrap_or("").starts_with(".rcade") {
                out.push(p);
            }
        }
    }
    let mut files = vec![];
    walk(dir, &mut files);
    let valid: Vec<&str> = valid.split('|').filter(|e| !e.is_empty()).collect();
    let takes = |e: &str| valid.contains(&e);
    let ext = |p: &std::path::Path| p.extension().and_then(|e| e.to_str()).unwrap_or("").to_ascii_lowercase();
    let mut chosen = files.iter().find(|p| takes(&ext(p))).or(files.first()).cloned();
    let disc = files.iter().find(|p| ["iso", "cso", "chd", "elf"].contains(&ext(p).as_str()));
    let mut cue: Option<&std::path::PathBuf> = None;
    let mut cue_ext = String::new();
    for p in &files {
        let e = ext(p);
        if !["cue", "ccd", "toc", "m3u"].contains(&e.as_str()) {
            continue;
        }
        if system == "psx" {
            if cue_ext != "m3u" && (cue.is_none() || e == "m3u") {
                cue = Some(p);
                cue_ext = e;
            }
        } else if !["cue", "ccd"].contains(&cue_ext.as_str()) && (cue.is_none() || ["cue", "ccd"].contains(&e.as_str())) {
            cue = Some(p);
            cue_ext = e;
        }
    }
    if disc.is_some() && ["iso", "cso", "chd", "elf"].iter().any(|e| takes(e)) {
        chosen = disc.cloned();
    } else if ["cue", "ccd", "toc", "m3u"].iter().any(|e| takes(e)) {
        if let Some(c) = cue {
            chosen = Some(c.clone());
        }
    }
    chosen
}

/// Windows: a core's call into the C runtime with an invalid argument (a null file, say)
/// ends the whole app by default. Linux, and the runtime RetroArch's Windows builds use,
/// return an error instead, which the cores expect; so does this, and it logs where the call
/// came from (module and offset, for build_native.sh's unstripped copies).
#[cfg(windows)]
pub fn guard_crt() {
    unsafe extern "C" fn handler(_e: *const u16, _f: *const u16, _file: *const u16, _line: u32, _r: usize) {
        use windows_sys::Win32::System::Diagnostics::Debug::RtlCaptureStackBackTrace;
        use windows_sys::Win32::System::LibraryLoader::{
            GetModuleFileNameW, GetModuleHandleExW, GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS, GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
        };
        let mut frames = [std::ptr::null_mut::<c_void>(); 16];
        let n = unsafe { RtlCaptureStackBackTrace(1, 16, frames.as_mut_ptr(), std::ptr::null_mut()) } as usize;
        let mut out = String::from("engine: a C runtime call got an invalid argument (it returns an error):");
        for &a in &frames[..n] {
            let mut m = std::ptr::null_mut();
            let ok = unsafe {
                GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT, a as *const u16, &mut m)
            };
            if ok == 0 {
                continue;
            }
            let mut name = [0u16; 260];
            let len = unsafe { GetModuleFileNameW(m, name.as_mut_ptr(), 260) } as usize;
            let path = String::from_utf16_lossy(&name[..len]);
            let file = path.rsplit('\\').next().unwrap_or(&path).to_string();
            out += &format!(" {file}+0x{:x}", a as usize - m as usize);
        }
        crate::config::log(&out);
    }
    unsafe extern "C" {
        fn _set_invalid_parameter_handler(h: Option<unsafe extern "C" fn(*const u16, *const u16, *const u16, u32, usize)>) -> usize;
    }
    unsafe { _set_invalid_parameter_handler(Some(handler)) };
}
