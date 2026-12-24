//! Where the engine's thread is, for the log when a game stops moving: the last call
//! between the core and the app, and whether it returned. A watchdog (start()) writes it
//! to the log when a running game has made no frame for 5 seconds.

use std::sync::atomic::{AtomicU64, Ordering};

pub const RUN: u32 = 1;
pub const ENV: u32 = 2;
pub const VIDEO: u32 = 3;
pub const AUDIO: u32 = 4;
pub const INPUT: u32 = 5;
pub const VFS_OPEN: u32 = 6;
pub const VFS_READ: u32 = 7;
pub const VFS_SEEK: u32 = 8;
pub const VFS_OTHER: u32 = 9;

const LEFT: u64 = 1 << 63;
static STAGE: AtomicU64 = AtomicU64::new(0);

pub struct Guard(u32);

/// In a call (`what`, with a number that tells more: the environment command, a size).
pub fn at(what: u32, detail: u32) -> Guard {
    STAGE.store(((what as u64) << 32) | detail as u64, Ordering::Relaxed);
    Guard(what)
}

impl Drop for Guard {
    fn drop(&mut self) {
        STAGE.fetch_or(LEFT, Ordering::Relaxed);
    }
}

pub fn describe() -> String {
    let v = STAGE.load(Ordering::Relaxed);
    let (what, detail, left) = (((v >> 32) & 0x7fff_ffff) as u32, v as u32, v & LEFT != 0);
    let name = match what {
        RUN => "the core's frame (retro_run)".to_string(),
        ENV => format!("an environment call ({detail})"),
        VIDEO => "handing over a picture".to_string(),
        AUDIO => "handing over sound".to_string(),
        INPUT => "reading the controls".to_string(),
        VFS_OPEN => "opening a file".to_string(),
        VFS_READ => format!("reading a file ({detail} bytes)"),
        VFS_SEEK => "seeking in a file".to_string(),
        VFS_OTHER => format!("a file call ({detail})"),
        _ => "starting".to_string(),
    };
    if left { format!("in the core, after {name}") } else { format!("in {name}") }
}

// ---- Windows: where exactly the engine's thread is (no debugger needed)

#[cfg(windows)]
static ENGINE_TID: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);

/// Called on the engine's thread when it starts.
pub fn mark_engine_thread() {
    #[cfg(windows)]
    ENGINE_TID.store(unsafe { windows_sys::Win32::System::Threading::GetCurrentThreadId() }, Ordering::Relaxed);
}

#[cfg(windows)]
fn module_offset(a: usize) -> Option<String> {
    use windows_sys::Win32::System::LibraryLoader::{
        GetModuleFileNameW, GetModuleHandleExW, GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS, GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
    };
    let mut m = std::ptr::null_mut();
    let ok = unsafe { GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT, a as *const u16, &mut m) };
    if ok == 0 {
        return None;
    }
    let mut name = [0u16; 260];
    let len = unsafe { GetModuleFileNameW(m, name.as_mut_ptr(), 260) } as usize;
    let path = String::from_utf16_lossy(&name[..len]);
    let file = path.rsplit('\\').next().unwrap_or(&path).to_string();
    Some(format!("{file}+0x{:x}", a - m as usize))
}

/// The engine thread's instruction pointer and the likely return addresses on its stack, as
/// module+offset (the thread is paused for the moment it takes).
#[cfg(windows)]
pub fn where_now() -> String {
    use windows_sys::Win32::System::Diagnostics::Debug::{GetThreadContext, ReadProcessMemory, CONTEXT, CONTEXT_CONTROL_AMD64};
    use windows_sys::Win32::System::Threading::{GetCurrentProcess, OpenThread, ResumeThread, SuspendThread, THREAD_GET_CONTEXT, THREAD_SUSPEND_RESUME};
    #[repr(C, align(16))]
    struct Ctx(CONTEXT);
    let tid = ENGINE_TID.load(Ordering::Relaxed);
    if tid == 0 {
        return "(unknown thread)".into();
    }
    unsafe {
        let h = OpenThread(THREAD_SUSPEND_RESUME | THREAD_GET_CONTEXT, 0, tid);
        if h.is_null() {
            return format!("(OpenThread failed: {})", windows_sys::Win32::Foundation::GetLastError());
        }
        let mut c: Ctx = std::mem::zeroed();
        c.0.ContextFlags = CONTEXT_CONTROL_AMD64;
        SuspendThread(h);
        let got = GetThreadContext(h, &mut c.0) != 0;
        let err = windows_sys::Win32::Foundation::GetLastError();
        // the stack while it's still: 16 KB from its top
        let mut stack = vec![0u64; 2048];
        let mut words = 0;
        if got {
            for chunk in 0..4 {
                let mut n = 0usize;
                let at = c.0.Rsp as usize + chunk * 4096;
                if ReadProcessMemory(GetCurrentProcess(), at as *const _, stack[chunk * 512..].as_mut_ptr() as *mut _, 4096, &mut n) == 0 {
                    break;
                }
                words += n / 8;
            }
        }
        ResumeThread(h);
        windows_sys::Win32::Foundation::CloseHandle(h);
        if !got {
            return format!("(GetThreadContext failed: {err})");
        }
        let mut out = format!("at {}", module_offset(c.0.Rip as usize).unwrap_or(format!("0x{:x}", c.0.Rip)));
        let mut seen = 0;
        for &v in &stack[..words] {
            if v < 0x10000 {
                continue;
            }
            if let Some(m) = module_offset(v as usize) {
                out += &format!(" < {m}");
                seen += 1;
                if seen >= 14 {
                    break;
                }
            }
        }
        out
    }
}
