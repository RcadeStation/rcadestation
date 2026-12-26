//! Windows: one virtual Xbox 360 controller per guest of a streamed game (hoststream.rs),
//! through the ViGEmBus driver, as vpad.rs does with uinput on Linux. Windows has no virtual
//! gamepads of its own; ViGEmBus is the free signed driver that Steam Input tools and DS4Windows
//! use. Without it, guests watch: install() offers it (one admin prompt).

use std::collections::HashMap;
use std::path::PathBuf;
use vigem_client::{Client, TargetId, XButtons, XGamepad, Xbox360Wired};

const DRIVER_URL: &str = "https://github.com/nefarius/ViGEmBus/releases/download/v1.22.0/ViGEmBus_1.22.0_x64_x86_arm64.exe";

struct Pad {
    target: Xbox360Wired<Client>,
    v: [i32; 24],
}

impl Pad {
    fn set(&mut self, pairs: &[(u32, i32)]) {
        for &(i, v) in pairs {
            if (i as usize) < self.v.len() {
                self.v[i as usize] = v;
            }
        }
        let on = |i: usize| self.v[i] != 0;
        // (the page's indices are libretro's: 0 B, 1 Y, 8 A, 9 X; an Xbox pad's A is the bottom one)
        let mut b = 0u16;
        for (i, bit) in [
            (0, XButtons::A),
            (1, XButtons::X),
            (2, XButtons::BACK),
            (3, XButtons::START),
            (4, XButtons::UP),
            (5, XButtons::DOWN),
            (6, XButtons::LEFT),
            (7, XButtons::RIGHT),
            (8, XButtons::B),
            (9, XButtons::Y),
            (10, XButtons::LB),
            (11, XButtons::RB),
            (14, XButtons::LTHUMB),
            (15, XButtons::RTHUMB),
        ] {
            if on(i) {
                b |= bit;
            }
        }
        let axis = |plus: usize, minus: usize, flip: bool| -> i16 {
            let x = (self.v[plus].clamp(0, 0x7fff) - self.v[minus].clamp(0, 0x7fff)).clamp(-32767, 32767);
            (if flip { -x } else { x }) as i16
        };
        let r = XGamepad {
            buttons: XButtons(b),
            left_trigger: if on(12) { 255 } else { 0 },
            right_trigger: if on(13) { 255 } else { 0 },
            // (the page's Y+ is down; XInput's is up)
            thumb_lx: axis(16, 17, false),
            thumb_ly: axis(18, 19, true),
            thumb_rx: axis(20, 21, false),
            thumb_ry: axis(22, 23, true),
        };
        let _ = self.target.update(&r);
    }
}

#[derive(Default)]
pub struct Pads {
    pads: HashMap<u8, Pad>,
    failed: bool,
}

impl Pads {
    /// The first time no pad can be made: why (to tell the lobby).
    pub fn input(&mut self, slot: u8, pairs: &[(u32, i32)]) -> Option<String> {
        if !self.pads.contains_key(&slot) {
            if self.failed {
                return None;
            }
            let made = Client::connect().map_err(|e| format!("{e:?}")).and_then(|c| {
                let mut t = Xbox360Wired::new(c, TargetId::XBOX360_WIRED);
                t.plugin().map_err(|e| format!("{e:?}"))?;
                t.wait_ready().map_err(|e| format!("{e:?}"))?;
                Ok(t)
            });
            match made {
                Ok(target) => {
                    crate::config::log(&format!("vpad: a virtual Xbox 360 controller for player {}", slot + 1));
                    self.pads.insert(slot, Pad { target, v: [0; 24] });
                }
                Err(e) => {
                    crate::config::log(&format!("vpad: can't make a controller for guests ({e}): is ViGEmBus installed?"));
                    self.failed = true;
                    return Some("this PC hasn't got the ViGEmBus controller driver".into());
                }
            }
        }
        if let Some(p) = self.pads.get_mut(&slot) {
            p.set(pairs);
        }
        None
    }

    pub fn release(&mut self, slot: u8) {
        if let Some(mut p) = self.pads.remove(&slot) {
            let _ = p.target.unplug();
        }
    }
}

/// Whether ViGEmBus is there to make controllers with.
pub fn driver_ready() -> bool {
    Client::connect().is_ok()
}

/// Asks the host whether to install ViGEmBus, and does (its installer, quietly, after the
/// Windows admin prompt). Ok(true): installed now.
pub async fn offer_install(http: &reqwest::Client) -> Result<bool, String> {
    use windows_sys::Win32::UI::WindowsAndMessaging::{MessageBoxW, IDYES, MB_ICONQUESTION, MB_SETFOREGROUND, MB_TOPMOST, MB_YESNO};
    let w = |s: &str| s.encode_utf16().chain(std::iter::once(0)).collect::<Vec<u16>>();
    let (text, title) = (
        w("Your guests' controllers need ViGEmBus, a free controller driver (the one Steam Input tools and DS4Windows use).\n\nInstall it now? Windows asks for permission once. Without it, guests can watch your game but not play."),
        w("RcadeStation: controllers for your guests"),
    );
    let owner = crate::owner_hwnd() as usize;
    let yes = tokio::task::spawn_blocking(move || unsafe { MessageBoxW(owner as _, text.as_ptr(), title.as_ptr(), MB_YESNO | MB_ICONQUESTION | MB_TOPMOST | MB_SETFOREGROUND) == IDYES })
        .await
        .unwrap_or(false);
    if !yes {
        return Ok(false);
    }
    let dest: PathBuf = crate::config::data_dir().join("tools").join("ViGEmBus_setup.exe");
    if !dest.exists() {
        crate::net::download(http, DRIVER_URL, None, &dest, &crate::net::Progress::default(), 0, 0).await?;
    }
    let ok = tokio::task::spawn_blocking(move || run_elevated(&dest, "/quiet /norestart")).await.map_err(|e| e.to_string())??;
    if !ok {
        return Err("the driver wasn't installed (the permission prompt was declined, or the installer failed)".into());
    }
    // (the bus can take a moment to appear)
    for _ in 0..20 {
        if driver_ready() {
            return Ok(true);
        }
        tokio::time::sleep(std::time::Duration::from_millis(500)).await;
    }
    Err("the driver was installed but isn't answering yet: start the game again".into())
}

/// Runs a program as administrator (the UAC prompt) and waits: whether it succeeded.
pub(crate) fn run_elevated(exe: &std::path::Path, args: &str) -> Result<bool, String> {
    use windows_sys::Win32::Foundation::CloseHandle;
    use windows_sys::Win32::System::Threading::{GetExitCodeProcess, WaitForSingleObject, INFINITE};
    use windows_sys::Win32::UI::Shell::{ShellExecuteExW, SEE_MASK_NOCLOSEPROCESS, SHELLEXECUTEINFOW};
    let w = |s: &str| s.encode_utf16().chain(std::iter::once(0)).collect::<Vec<u16>>();
    let (verb, file, params) = (w("runas"), w(&exe.to_string_lossy()), w(args));
    unsafe {
        let mut info: SHELLEXECUTEINFOW = std::mem::zeroed();
        info.cbSize = std::mem::size_of::<SHELLEXECUTEINFOW>() as u32;
        info.fMask = SEE_MASK_NOCLOSEPROCESS;
        info.lpVerb = verb.as_ptr();
        info.lpFile = file.as_ptr();
        info.lpParameters = params.as_ptr();
        info.nShow = 0;
        if ShellExecuteExW(&mut info) == 0 || info.hProcess.is_null() {
            return Ok(false);
        }
        WaitForSingleObject(info.hProcess, INFINITE);
        let mut code = 1u32;
        GetExitCodeProcess(info.hProcess, &mut code);
        CloseHandle(info.hProcess);
        Ok(code == 0 || code == 3010)
    }
}
