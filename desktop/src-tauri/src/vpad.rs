//! Virtual controllers for the guests of a hosted stream (hoststream.rs), on Linux.
//!
//! Each guest's controller becomes an Xbox 360 pad through /dev/uinput, so the emulator
//! program (xemu, RPCS3, Cemu) sees one more controller plugged in. Desktops give the
//! logged-in user /dev/uinput (systemd's uaccess); without it guests can watch but not play.
//!
//! Input comes as the site's guest page sends it (netplay.js, EmulatorJS's numbering, the
//! libretro pad): 0 B, 1 Y, 2 Select, 3 Start, 4-7 Up Down Left Right, 8 A, 9 X, 10 L,
//! 11 R, 12 L2, 13 R2, 14 L3, 15 R3; 16-23 the sticks as half-axes (left X+, X-, Y+, Y-,
//! then the right stick), 0..0x7fff. libretro's B is the bottom face button: Xbox A.

use std::collections::HashMap;
use std::fs::File;
use std::io::Write;
use std::os::fd::AsRawFd;

const EV_SYN: u16 = 0;
const EV_KEY: u16 = 1;
const EV_ABS: u16 = 3;
const SYN_REPORT: u16 = 0;

const BTN_SOUTH: u16 = 0x130;
const BTN_EAST: u16 = 0x131;
const BTN_NORTH: u16 = 0x133;
const BTN_WEST: u16 = 0x134;
const BTN_TL: u16 = 0x136;
const BTN_TR: u16 = 0x137;
const BTN_SELECT: u16 = 0x13a;
const BTN_START: u16 = 0x13b;
const BTN_MODE: u16 = 0x13c;
const BTN_THUMBL: u16 = 0x13d;
const BTN_THUMBR: u16 = 0x13e;

const ABS_X: u16 = 0;
const ABS_Y: u16 = 1;
const ABS_Z: u16 = 2;
const ABS_RX: u16 = 3;
const ABS_RY: u16 = 4;
const ABS_RZ: u16 = 5;
const ABS_HAT0X: u16 = 0x10;
const ABS_HAT0Y: u16 = 0x11;

// ioctl numbers (linux/uinput.h): _IOW('U', n, int) and _IO('U', n)
const UI_SET_EVBIT: libc::c_ulong = 0x4004_5564;
const UI_SET_KEYBIT: libc::c_ulong = 0x4004_5565;
const UI_SET_ABSBIT: libc::c_ulong = 0x4004_5567;
const UI_DEV_SETUP: libc::c_ulong = 0x405c_5503;
const UI_ABS_SETUP: libc::c_ulong = 0x401c_5504;
const UI_DEV_CREATE: libc::c_ulong = 0x5501;
const UI_DEV_DESTROY: libc::c_ulong = 0x5502;

#[repr(C)]
struct InputId {
    bustype: u16,
    vendor: u16,
    product: u16,
    version: u16,
}
#[repr(C)]
struct UinputSetup {
    id: InputId,
    name: [u8; 80],
    ff_effects_max: u32,
}
#[repr(C)]
struct AbsInfo {
    value: i32,
    minimum: i32,
    maximum: i32,
    fuzz: i32,
    flat: i32,
    resolution: i32,
}
#[repr(C)]
struct UinputAbsSetup {
    code: u16,
    _pad: u16,
    info: AbsInfo,
}
#[repr(C)]
struct InputEvent {
    time: libc::timeval,
    kind: u16,
    code: u16,
    value: i32,
}

struct Pad {
    f: File,
    /// the guest page's values by index (half-axes kept apart until they're combined)
    v: [i32; 24],
}

impl Pad {
    fn new(n: u8) -> std::io::Result<Pad> {
        let f = std::fs::OpenOptions::new().write(true).open("/dev/uinput")?;
        let fd = f.as_raw_fd();
        unsafe {
            let ck = |r: i32| if r < 0 { Err(std::io::Error::last_os_error()) } else { Ok(()) };
            ck(libc::ioctl(fd, UI_SET_EVBIT, EV_KEY as libc::c_int))?;
            for b in [BTN_SOUTH, BTN_EAST, BTN_NORTH, BTN_WEST, BTN_TL, BTN_TR, BTN_SELECT, BTN_START, BTN_MODE, BTN_THUMBL, BTN_THUMBR] {
                ck(libc::ioctl(fd, UI_SET_KEYBIT, b as libc::c_int))?;
            }
            ck(libc::ioctl(fd, UI_SET_EVBIT, EV_ABS as libc::c_int))?;
            let axes: [(u16, i32, i32, i32, i32); 8] = [
                (ABS_X, -32768, 32767, 16, 128),
                (ABS_Y, -32768, 32767, 16, 128),
                (ABS_RX, -32768, 32767, 16, 128),
                (ABS_RY, -32768, 32767, 16, 128),
                (ABS_Z, 0, 255, 0, 0),
                (ABS_RZ, 0, 255, 0, 0),
                (ABS_HAT0X, -1, 1, 0, 0),
                (ABS_HAT0Y, -1, 1, 0, 0),
            ];
            for (code, min, max, fuzz, flat) in axes {
                ck(libc::ioctl(fd, UI_SET_ABSBIT, code as libc::c_int))?;
                let s = UinputAbsSetup { code, _pad: 0, info: AbsInfo { value: 0, minimum: min, maximum: max, fuzz, flat, resolution: 0 } };
                ck(libc::ioctl(fd, UI_ABS_SETUP, &s))?;
            }
            let mut nm = [0u8; 80];
            // (the name SDL and the emulators know an Xbox 360 pad by; the player number for the log)
            let label = name(n);
            nm[..label.len().min(79)].copy_from_slice(&label.as_bytes()[..label.len().min(79)]);
            let setup = UinputSetup { id: InputId { bustype: 0x03, vendor: 0x045e, product: 0x028e, version: 0x0114 }, name: nm, ff_effects_max: 0 };
            ck(libc::ioctl(fd, UI_DEV_SETUP, &setup))?;
            ck(libc::ioctl(fd, UI_DEV_CREATE))?;
        }
        Ok(Pad { f, v: [0; 24] })
    }

    fn emit(&mut self, evs: &[(u16, u16, i32)]) {
        let mut buf = Vec::with_capacity((evs.len() + 1) * std::mem::size_of::<InputEvent>());
        for &(kind, code, value) in evs.iter().chain(std::iter::once(&(EV_SYN, SYN_REPORT, 0))) {
            let e = InputEvent { time: libc::timeval { tv_sec: 0, tv_usec: 0 }, kind, code, value };
            let b = unsafe { std::slice::from_raw_parts(&e as *const InputEvent as *const u8, std::mem::size_of::<InputEvent>()) };
            buf.extend_from_slice(b);
        }
        let _ = self.f.write_all(&buf);
    }

    fn set(&mut self, pairs: &[(u32, i32)]) {
        for &(i, v) in pairs {
            if (i as usize) < self.v.len() {
                self.v[i as usize] = v;
            }
        }
        let b = |i: usize| (self.v[i] != 0) as i32;
        let axis = |plus: usize, minus: usize, flip: bool| {
            let x = (self.v[plus].clamp(0, 0x7fff) - self.v[minus].clamp(0, 0x7fff)).clamp(-32768, 32767);
            if flip { -x } else { x }
        };
        let evs = [
            (EV_KEY, BTN_SOUTH, b(0)),
            (EV_KEY, BTN_WEST, b(1)),
            (EV_KEY, BTN_SELECT, b(2)),
            (EV_KEY, BTN_START, b(3)),
            (EV_KEY, BTN_EAST, b(8)),
            (EV_KEY, BTN_NORTH, b(9)),
            (EV_KEY, BTN_TL, b(10)),
            (EV_KEY, BTN_TR, b(11)),
            (EV_KEY, BTN_THUMBL, b(14)),
            (EV_KEY, BTN_THUMBR, b(15)),
            (EV_ABS, ABS_Z, if self.v[12] != 0 { 255 } else { 0 }),
            (EV_ABS, ABS_RZ, if self.v[13] != 0 { 255 } else { 0 }),
            (EV_ABS, ABS_HAT0X, b(7) - b(6)),
            (EV_ABS, ABS_HAT0Y, b(5) - b(4)),
            // (the page's Y+ is down, as evdev's)
            (EV_ABS, ABS_X, axis(16, 17, false)),
            (EV_ABS, ABS_Y, axis(18, 19, false)),
            (EV_ABS, ABS_RX, axis(20, 21, false)),
            (EV_ABS, ABS_RY, axis(22, 23, false)),
        ];
        self.emit(&evs);
    }
}

impl Drop for Pad {
    fn drop(&mut self) {
        unsafe {
            libc::ioctl(self.f.as_raw_fd(), UI_DEV_DESTROY);
        }
    }
}

fn name(slot: u8) -> String {
    format!("Microsoft X-Box 360 pad (RcadeStation guest {})", slot + 1)
}

/// The GUID SDL gives a guest's pad (bus, CRC-16 of the name, vendor, product, version, all
/// little-endian), so an emulator's settings can put it in its own port before it appears.
pub fn sdl_guid(slot: u8) -> String {
    let mut crc: u16 = 0;
    for b in name(slot).bytes() {
        crc ^= b as u16;
        for _ in 0..8 {
            crc = if crc & 1 != 0 { (crc >> 1) ^ 0xA001 } else { crc >> 1 };
        }
    }
    let w = |v: u16| format!("{:02x}{:02x}", v & 0xff, v >> 8);
    format!("{}{}{}0000{}0000{}0000", w(0x03), w(crc), w(0x045e), w(0x028e), w(0x0114))
}

#[cfg(test)]
mod tests {
    #[test]
    fn guid_matches_sdl() {
        // (what SDL showed for player 2's pad in xemu, 2026-12-24)
        assert_eq!(super::sdl_guid(1), "030002715e0400008e02000014010000");
    }
}

/// One virtual pad per guest player slot, made on the guest's first input.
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
            match Pad::new(slot) {
                Ok(p) => {
                    crate::config::log(&format!("vpad: controller for player {} plugged in", slot + 1));
                    self.pads.insert(slot, p);
                }
                Err(e) => {
                    crate::config::log(&format!("vpad: can't make a controller for guests ({e}): /dev/uinput isn't open to this user"));
                    self.failed = true;
                    return Some(format!("this PC doesn't let the app add controllers (/dev/uinput: {e})"));
                }
            }
        }
        if let Some(p) = self.pads.get_mut(&slot) {
            p.set(pairs);
        }
        None
    }

    /// Everything let go (the guest dropped out); the pad stays plugged in for their return.
    pub fn release(&mut self, slot: u8) {
        if let Some(p) = self.pads.get_mut(&slot) {
            p.v = [0; 24];
            p.set(&[]);
        }
    }
}
