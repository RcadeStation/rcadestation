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
    loop {
        while let Some(ev) = g.next_event_blocking(Some(Duration::from_millis(500))) {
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

/// Windows test builds: the first Xbox controller as a RetroPad (libretro's
/// bit order), for playing before the web player drives the input.
#[cfg(windows)]
pub fn xinput_retropad(port: u32) -> Option<u16> {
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
    // (XInput bit, RetroPad id): face buttons by position, as RetroArch does
    const MAP: [(u16, u16); 12] = [
        (0x1000, 0), (0x4000, 1), (0x0020, 2), (0x0010, 3), (0x0001, 4), (0x0002, 5),
        (0x0004, 6), (0x0008, 7), (0x2000, 8), (0x8000, 9), (0x0100, 10), (0x0200, 11),
    ];
    let mut out = 0u16;
    for (x, r) in MAP {
        if b & x != 0 {
            out |= 1 << r;
        }
    }
    // the left stick as the D-pad too
    if st.ly > 16000 { out |= 1 << 4 }
    if st.ly < -16000 { out |= 1 << 5 }
    if st.lx < -16000 { out |= 1 << 6 }
    if st.lx > 16000 { out |= 1 << 7 }
    Some(out)
}
