//! The controller while a game runs in another program: the Guide button
//! pauses the game and opens the RcadeStation menu over it, and the D-pad,
//! left stick, A and B move through that menu.
//!
//! Read straight from the system (evdev on Linux, XInput on Windows), so it
//! works while the emulator has the focus.

use std::time::Duration;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Pad {
    Guide,
    Up,
    Down,
    Left,
    Right,
    Accept,
    Back,
}

impl Pad {
    pub fn name(self) -> &'static str {
        match self {
            Pad::Guide => "guide",
            Pad::Up => "up",
            Pad::Down => "down",
            Pad::Left => "left",
            Pad::Right => "right",
            Pad::Accept => "accept",
            Pad::Back => "back",
        }
    }
}

/// Watch every controller on a thread of its own; `on` gets each press.
pub fn watch(on: impl Fn(Pad) + Send + 'static) {
    std::thread::Builder::new()
        .name("pad".into())
        .spawn(move || run(on))
        .ok();
}

/// A controller as the page's navigator.getGamepads() gives one, in the "standard" layout
/// (Linux: read here, not by the web view: WebKitGTK's reading of an Xbox pad froze now and then,
/// a button left held while the player mashed it, so games ignored the presses; 2026-12-26)
#[derive(serde::Serialize, Clone, PartialEq)]
pub struct PadSnap {
    pub index: usize,
    pub id: String,
    pub buttons: Vec<f32>,
    pub axes: [f32; 4],
}

/// The pages that take the app's reading of the controllers (bridge.js: pad_feed)
/// (None: a controller whose layout isn't known here is plugged in, so the page keeps the web
/// view's reading of them all)
pub static PAD_FEEDS: std::sync::Mutex<Vec<tauri::ipc::Channel<Option<Vec<PadSnap>>>>> = std::sync::Mutex::new(Vec::new());
static PAD_LAST: std::sync::Mutex<Option<Vec<PadSnap>>> = std::sync::Mutex::new(None);

/// The latest reading, to a page that has just asked for it, and then every change
pub fn add_feed(ch: tauri::ipc::Channel<Option<Vec<PadSnap>>>) {
    let _ = ch.send(PAD_LAST.lock().unwrap().clone());
    let mut f = PAD_FEEDS.lock().unwrap();
    f.push(ch);
    // (pages come and go: the newest few)
    let n = f.len();
    if n > 6 {
        f.drain(..n - 6);
    }
}

/// Each controller's buttons and sticks, kept from gilrs' events (its stored state misses some:
/// a Bluetooth Xbox pad's D-pad came only as events, so it read as never pressed; 2026-12-26)
#[cfg(target_os = "linux")]
type Held = std::collections::HashMap<gilrs::GamepadId, ([f32; 17], [f32; 4])>;

#[cfg(target_os = "linux")]
const ORDER: [gilrs::Button; 17] = {
    use gilrs::Button;
    [
        Button::South, Button::East, Button::West, Button::North, Button::LeftTrigger, Button::RightTrigger,
        Button::LeftTrigger2, Button::RightTrigger2, Button::Select, Button::Start, Button::LeftThumb, Button::RightThumb,
        Button::DPadUp, Button::DPadDown, Button::DPadLeft, Button::DPadRight, Button::Mode,
    ]
};

/// A pad gilrs has no layout for but its driver's, laid out as an Xbox pad over Bluetooth is
/// (hid-microsoft: right stick on Z/RZ, triggers on GAS/BRAKE, X and Y the other way round),
/// which gilrs' default reads wrong. Told by the device's axes in sysfs.
#[cfg(target_os = "linux")]
fn bt_xbox_layout(gp: &gilrs::Gamepad) -> bool {
    if gp.mapping_source() != gilrs::MappingSource::Driver {
        return false;
    }
    let (v, p) = (gp.vendor_id().unwrap_or(0), gp.product_id().unwrap_or(0));
    let Ok(dir) = std::fs::read_dir("/sys/class/input") else { return false };
    for d in dir.flatten() {
        let dev = d.path().join("device");
        let read = |f: &str| std::fs::read_to_string(dev.join(f)).unwrap_or_default().trim().to_string();
        if !d.file_name().to_string_lossy().starts_with("event") || read("name") != gp.name() {
            continue;
        }
        if u16::from_str_radix(&read("id/vendor"), 16).ok() != Some(v) || u16::from_str_radix(&read("id/product"), 16).ok() != Some(p) {
            continue;
        }
        let abs = read("capabilities/abs");
        let low = abs.split_whitespace().last().and_then(|w| u64::from_str_radix(w, 16).ok()).unwrap_or(0);
        return low & (1 << 9) != 0 && low & (1 << 10) != 0 && low & (1 << 2) != 0 && low & (1 << 5) != 0;
    }
    false
}

#[cfg(target_os = "linux")]
fn hold(held: &mut Held, ev: &gilrs::Event, bt: bool) {
    use gilrs::{Axis, EventType};
    let e = held.entry(ev.id).or_insert(([0.0; 17], [0.0; 4]));
    if bt {
        let raw = |c: &gilrs::ev::Code| c.into_u32();
        match ev.event {
            // (X is BTN_X/0x133, gilrs' North; Y is 0x134, its West)
            EventType::ButtonChanged(_, v, c) if matches!(raw(&c), 0x10133 | 0x10134) => {
                e.0[if raw(&c) == 0x10133 { 2 } else { 3 }] = v;
                return;
            }
            EventType::ButtonPressed(_, c) | EventType::ButtonReleased(_, c) if matches!(raw(&c), 0x10133 | 0x10134) => {
                e.0[if raw(&c) == 0x10133 { 2 } else { 3 }] = if matches!(ev.event, EventType::ButtonPressed(..)) { 1.0 } else { 0.0 };
                return;
            }
            EventType::AxisChanged(_, v, c) => match raw(&c) & 0xffff {
                2 => { e.1[2] = v; return; }
                5 => { e.1[3] = v; return; }
                9 => { e.0[7] = ((v + 1.0) / 2.0).clamp(0.0, 1.0); return; }
                10 => { e.0[6] = ((v + 1.0) / 2.0).clamp(0.0, 1.0); return; }
                _ => {}
            },
            _ => {}
        }
    }
    let set_b = |e: &mut ([f32; 17], [f32; 4]), b: gilrs::Button, v: f32| {
        if let Some(i) = ORDER.iter().position(|x| *x == b) {
            e.0[i] = v;
        }
    };
    match ev.event {
        EventType::ButtonChanged(b, v, _) => set_b(e, b, v),
        EventType::ButtonPressed(b, _) => if !matches!(b, gilrs::Button::LeftTrigger2 | gilrs::Button::RightTrigger2) { set_b(e, b, 1.0) },
        EventType::ButtonReleased(b, _) => set_b(e, b, 0.0),
        EventType::AxisChanged(a, v, _) => {
            // (y down is + in the page's layout, up in gilrs')
            match a {
                Axis::LeftStickX => e.1[0] = v,
                Axis::LeftStickY => e.1[1] = -v,
                Axis::RightStickX => e.1[2] = v,
                Axis::RightStickY => e.1[3] = -v,
                _ => {}
            }
        }
        EventType::Disconnected => {
            held.remove(&ev.id);
        }
        _ => {}
    }
}

#[cfg(target_os = "linux")]
fn snapshot(g: &gilrs::Gilrs, held: &Held) -> Option<Vec<PadSnap>> {
    let mut out = Vec::new();
    for (id, gp) in g.gamepads() {
        if !gp.is_connected() {
            continue;
        }
        if gp.mapping_source() == gilrs::MappingSource::None {
            static TOLD: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
            if !TOLD.swap(true, std::sync::atomic::Ordering::Relaxed) {
                crate::config::log(&format!("pads: {} has no known layout here: the page reads the controllers itself", gp.name()));
            }
            return None;
        }
        let (buttons, axes) = held.get(&id).copied().unwrap_or(([0.0; 17], [0.0; 4]));
        let (v, p) = (gp.vendor_id().unwrap_or(0), gp.product_id().unwrap_or(0));
        out.push(PadSnap {
            index: usize::from(id),
            id: format!("{} (STANDARD GAMEPAD Vendor: {v:04x} Product: {p:04x})", gp.name()),
            buttons: buttons.to_vec(),
            axes,
        });
    }
    out.sort_by_key(|s| s.index);
    Some(out)
}

/// Send the reading to the pages when it changed
#[cfg(target_os = "linux")]
fn publish(g: &gilrs::Gilrs, held: &Held) {
    let now = snapshot(g, held);
    {
        let mut last = PAD_LAST.lock().unwrap();
        if *last == now {
            return;
        }
        *last = now.clone();
    }
    let mut f = PAD_FEEDS.lock().unwrap();
    f.retain(|ch| ch.send(now.clone()).is_ok());
}

/// The left stick as a D-pad: one press when it crosses the edge.
#[derive(Default)]
struct Stick {
    x: i8,
    y: i8,
}

impl Stick {
    /// New direction pressed, if any (x, y each -1, 0 or 1; y up = 1).
    fn update(&mut self, x: f32, y: f32) -> Option<Pad> {
        let q = |v: f32, was: i8| -> i8 {
            if v > 0.6 { 1 } else if v < -0.6 { -1 } else if v.abs() < 0.35 { 0 } else { was }
        };
        let (nx, ny) = (q(x, self.x), q(y, self.y));
        let mut out = None;
        if ny != self.y && ny != 0 {
            out = Some(if ny > 0 { Pad::Up } else { Pad::Down });
        } else if nx != self.x && nx != 0 {
            out = Some(if nx > 0 { Pad::Right } else { Pad::Left });
        }
        self.x = nx;
        self.y = ny;
        out
    }
}

#[cfg(target_os = "linux")]
fn run(on: impl Fn(Pad)) {
    use gilrs::{Axis, Button, EventType, Gilrs};
    let mut g = loop {
        match Gilrs::new() {
            Ok(g) => break g,
            Err(gilrs::Error::NotImplemented(g)) => break g,
            Err(_) => std::thread::sleep(Duration::from_secs(5)),
        }
    };
    let mut sticks: std::collections::HashMap<gilrs::GamepadId, (f32, f32, Stick)> = Default::default();
    let mut held = Held::default();
    let mut bt_pads: std::collections::HashMap<gilrs::GamepadId, bool> = Default::default();
    publish(&g, &held);
    loop {
        while let Some(ev) = g.next_event_blocking(Some(Duration::from_millis(500))) {
            // (every event, then the rest already waiting, then one reading for the page)
            let mut evs = vec![ev];
            while let Some(e) = g.next_event() {
                evs.push(e);
            }
            for ev in evs {
            let bt = *bt_pads.entry(ev.id).or_insert_with(|| bt_xbox_layout(&g.gamepad(ev.id)));
            if matches!(ev.event, EventType::Disconnected) {
                bt_pads.remove(&ev.id);
            }
            hold(&mut held, &ev, bt);
            match ev.event {
                EventType::ButtonPressed(b, _) => {
                    let p = match b {
                        Button::Mode => Some(Pad::Guide),
                        Button::DPadUp => Some(Pad::Up),
                        Button::DPadDown => Some(Pad::Down),
                        Button::DPadLeft => Some(Pad::Left),
                        Button::DPadRight => Some(Pad::Right),
                        Button::South => Some(Pad::Accept),
                        Button::East => Some(Pad::Back),
                        _ => None,
                    };
                    if let Some(p) = p {
                        on(p);
                    }
                }
                EventType::AxisChanged(a @ (Axis::LeftStickX | Axis::LeftStickY), v, _) => {
                    let e = sticks.entry(ev.id).or_insert((0.0, 0.0, Stick::default()));
                    if a == Axis::LeftStickX { e.0 = v } else { e.1 = v }
                    if let Some(p) = e.2.update(e.0, e.1) {
                        on(p);
                    }
                }
                EventType::Disconnected => {
                    sticks.remove(&ev.id);
                }
                _ => {}
            }
            }
            publish(&g, &held);
        }
        publish(&g, &held);
    }
}

#[cfg(windows)]
fn run(on: impl Fn(Pad)) {
    use windows_sys::Win32::System::LibraryLoader::{GetProcAddress, LoadLibraryA};
    #[repr(C)]
    #[derive(Default, Clone, Copy)]
    struct State {
        packet: u32,
        buttons: u16,
        lt: u8,
        rt: u8,
        lx: i16,
        ly: i16,
        rx: i16,
        ry: i16,
    }
    // XInputGetStateEx (ordinal 100) also reports the Guide button
    type GetState = unsafe extern "system" fn(u32, *mut State) -> u32;
    let get: Option<GetState> = unsafe {
        let mut f = None;
        for dll in [&b"xinput1_4.dll\0"[..], &b"xinput1_3.dll\0"[..]] {
            let h = LoadLibraryA(dll.as_ptr());
            if !h.is_null() {
                if let Some(p) = GetProcAddress(h, 100usize as *const u8) {
                    f = Some(std::mem::transmute::<_, GetState>(p));
                    break;
                }
            }
        }
        f
    };
    let Some(get) = get else { return };
    const MAP: [(u16, Pad); 7] = [
        (0x0400, Pad::Guide),
        (0x0001, Pad::Up),
        (0x0002, Pad::Down),
        (0x0004, Pad::Left),
        (0x0008, Pad::Right),
        (0x1000, Pad::Accept),
        (0x2000, Pad::Back),
    ];
    let mut prev = [0u16; 4];
    let mut sticks: [Stick; 4] = Default::default();
    let mut connected = [true; 4];
    let mut tick = 0u32;
    loop {
        for i in 0..4 {
            // an empty slot is checked once a second (asking is slow)
            if !connected[i] && tick % 60 != 0 {
                continue;
            }
            let mut s = State::default();
            if unsafe { get(i as u32, &mut s) } != 0 {
                connected[i] = false;
                prev[i] = 0;
                continue;
            }
            connected[i] = true;
            let pressed = s.buttons & !prev[i];
            prev[i] = s.buttons;
            for (bit, p) in MAP {
                if pressed & bit != 0 {
                    on(p);
                }
            }
            if let Some(p) = sticks[i].update(s.lx as f32 / 32767.0, s.ly as f32 / 32767.0) {
                on(p);
            }
        }
        tick = tick.wrapping_add(1);
        std::thread::sleep(Duration::from_millis(16));
    }
}

#[cfg(not(any(target_os = "linux", windows)))]
fn run(_on: impl Fn(Pad)) {}

// ------------------------------------------------------------------ the emulator's process

/// Stop or continue a running emulator (and what it started) while the menu is open.
#[cfg(unix)]
pub fn pause(pid: u32, on: bool) {
    // the emulator runs in a process group of its own (see play.rs)
    unsafe {
        libc::killpg(pid as i32, if on { libc::SIGSTOP } else { libc::SIGCONT });
    }
}

#[cfg(windows)]
pub fn pause(pid: u32, on: bool) {
    use windows_sys::Win32::Foundation::CloseHandle;
    use windows_sys::Win32::System::LibraryLoader::{GetModuleHandleA, GetProcAddress};
    use windows_sys::Win32::System::Threading::{OpenProcess, PROCESS_SUSPEND_RESUME};
    type F = unsafe extern "system" fn(windows_sys::Win32::Foundation::HANDLE) -> i32;
    unsafe {
        let nt = GetModuleHandleA(b"ntdll.dll\0".as_ptr());
        if nt.is_null() {
            return;
        }
        let name: &[u8] = if on { b"NtSuspendProcess\0" } else { b"NtResumeProcess\0" };
        let Some(f) = GetProcAddress(nt, name.as_ptr()) else { return };
        let f: F = std::mem::transmute(f);
        let h = OpenProcess(PROCESS_SUSPEND_RESUME, 0, pid);
        if !h.is_null() {
            f(h);
            CloseHandle(h);
        }
    }
}

/// Ask the emulator to quit the way its own close button would (it saves what it saves then).
/// One that doesn't (RPCS3 with no window of its own ignores both) is stopped after 5 seconds.
#[cfg(unix)]
pub fn close(pid: u32) {
    unsafe {
        libc::killpg(pid as i32, libc::SIGCONT);
        libc::killpg(pid as i32, libc::SIGTERM);
    }
    std::thread::spawn(move || {
        for _ in 0..50 {
            std::thread::sleep(std::time::Duration::from_millis(100));
            // (the group is gone once every process in it ended)
            if unsafe { libc::killpg(pid as i32, 0) } != 0 {
                return;
            }
        }
        eprintln!("emulator didn't close: stopped");
        unsafe {
            libc::killpg(pid as i32, libc::SIGKILL);
        }
    });
}

#[cfg(windows)]
pub fn close(pid: u32) {
    use windows_sys::Win32::Foundation::{HWND, LPARAM};
    use windows_sys::Win32::UI::WindowsAndMessaging::{EnumWindows, GetWindowThreadProcessId, PostMessageW, WM_CLOSE};
    pause(pid, false);
    unsafe extern "system" fn each(h: HWND, l: LPARAM) -> i32 {
        let mut owner = 0u32;
        GetWindowThreadProcessId(h, &mut owner);
        if owner == l as u32 {
            PostMessageW(h, WM_CLOSE, 0, 0);
        }
        1
    }
    unsafe {
        EnumWindows(Some(each), pid as LPARAM);
    }
    std::thread::spawn(move || unsafe {
        use windows_sys::Win32::Foundation::{CloseHandle, WAIT_TIMEOUT};
        use windows_sys::Win32::System::Threading::{OpenProcess, TerminateProcess, WaitForSingleObject, PROCESS_SYNCHRONIZE, PROCESS_TERMINATE};
        let h = OpenProcess(PROCESS_SYNCHRONIZE | PROCESS_TERMINATE, 0, pid);
        if h.is_null() {
            return;
        }
        if WaitForSingleObject(h, 5000) == WAIT_TIMEOUT {
            eprintln!("emulator didn't close: stopped");
            TerminateProcess(h, 1);
        }
        CloseHandle(h);
    });
}

/// An Xbox controller (XInput slot 0..3) as a RetroPad (libretro's bit order) and its sticks
/// (left x, left y, right x, right y; down is +), or None when nothing is in that slot.
#[cfg(windows)]
pub fn xinput_pad(port: u32) -> Option<(u16, [i16; 4])> {
    use windows_sys::Win32::System::LibraryLoader::{GetProcAddress, LoadLibraryA};
    #[repr(C)]
    #[derive(Default)]
    struct State {
        packet: u32,
        buttons: u16,
        lt: u8,
        rt: u8,
        lx: i16,
        ly: i16,
        rx: i16,
        ry: i16,
    }
    type GetState = unsafe extern "system" fn(u32, *mut State) -> u32;
    static F: std::sync::OnceLock<Option<usize>> = std::sync::OnceLock::new();
    let f = (*F.get_or_init(|| unsafe {
        let h = LoadLibraryA(b"xinput1_4.dll\0".as_ptr());
        if h.is_null() {
            return None;
        }
        GetProcAddress(h, b"XInputGetState\0".as_ptr()).map(|p| p as usize)
    }))?;
    let get: GetState = unsafe { std::mem::transmute(f) };
    let mut st = State::default();
    if unsafe { get(port, &mut st) } != 0 {
        return None;
    }
    let b = st.buttons;
    // (XInput bit, RetroPad id): face buttons by position, as RetroArch does; the sticks' clicks too
    const MAP: [(u16, u16); 14] = [
        (0x1000, 0), (0x4000, 1), (0x0020, 2), (0x0010, 3), (0x0001, 4), (0x0002, 5),
        (0x0004, 6), (0x0008, 7), (0x2000, 8), (0x8000, 9), (0x0100, 10), (0x0200, 11),
        (0x0040, 14), (0x0080, 15),
    ];
    let mut out = 0u16;
    for (x, r) in MAP {
        if b & x != 0 {
            out |= 1 << r;
        }
    }
    if st.lt > 64 { out |= 1 << 12 }
    if st.rt > 64 { out |= 1 << 13 }
    // the left stick as the D-pad too (the page's standard layout does the same)
    if st.ly > 16000 { out |= 1 << 4 }
    if st.ly < -16000 { out |= 1 << 5 }
    if st.lx < -16000 { out |= 1 << 6 }
    if st.lx > 16000 { out |= 1 << 7 }
    let dz = |v: i16| if v.unsigned_abs() < 8000 { 0 } else { v };
    let inv = |v: i16| dz(v).saturating_neg();
    Some((out, [dz(st.lx), inv(st.ly), dz(st.rx), inv(st.ry)]))
}

/// The first Xbox controller as a RetroPad, for the test builds' spike.
#[cfg(windows)]
pub fn xinput_retropad(port: u32) -> Option<u16> {
    xinput_pad(port).map(|p| p.0)
}

/// How many controllers the page sees: (Xbox ones, all), from the page (engine_pads)
pub static PAGE_PADS: std::sync::Mutex<Option<(usize, usize)>> = std::sync::Mutex::new(None);

/// Windows: WebView2 never sees an Xbox controller plugged in after the app started (a friend's
/// second pad for 2-player Super Mario Bros. 3, 2026-12-26). The app reads Xbox controllers
/// itself, and any beyond the ones the page sees play as the next players, until the app restarts.
#[cfg(windows)]
pub fn watch_unseen(app: tauri::AppHandle) {
    std::thread::spawn(move || {
        let mut connected = [false; 4];
        let mut last_scan = std::time::Instant::now() - std::time::Duration::from_secs(5);
        let mut told = [false; 4];
        loop {
            let game = crate::current_engine(&app).ok();
            let page = *PAGE_PADS.lock().unwrap();
            let (Some(g), Some((page_x, page_all))) = (game, page) else {
                std::thread::sleep(std::time::Duration::from_millis(250));
                continue;
            };
            // (an empty slot is slow to ask about: those once a second)
            let rescan = last_scan.elapsed() >= std::time::Duration::from_secs(1);
            if rescan {
                last_scan = std::time::Instant::now();
            }
            let mut pads = Vec::new();
            for slot in 0..4u32 {
                if !connected[slot as usize] && !rescan {
                    continue;
                }
                let p = xinput_pad(slot);
                connected[slot as usize] = p.is_some();
                if let Some(p) = p {
                    pads.push(p);
                }
            }
            let mut native = [0u16; 4];
            let mut sticks = [[0i16; 4]; 4];
            for (k, (bits, a)) in pads.into_iter().skip(page_x).enumerate() {
                let port = page_all + k;
                if port >= 4 {
                    break;
                }
                native[port] = bits;
                sticks[port] = a;
                if !told[port] {
                    told[port] = true;
                    crate::config::log(&format!("pads: an Xbox controller the web view doesn't see (plugged in after the app started) plays as player {}", port + 1));
                }
            }
            *g.native.lock().unwrap() = native;
            *g.native_analog.lock().unwrap() = sticks;
            std::thread::sleep(std::time::Duration::from_millis(4));
        }
    });
}
