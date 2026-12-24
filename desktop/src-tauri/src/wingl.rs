//! Windows: an OpenGL context of the app's own (on a hidden window), and
//! WGL_NV_DX_interop2, so the shader runner (shader.rs) draws into a Direct3D
//! texture that the game layer shows. AMD, NVIDIA and Intel drivers have it.

use std::ffi::{c_void, CString};
use windows::core::{s, w, PCSTR};
use windows::Win32::Foundation::{HANDLE, HWND};
use windows::Win32::Graphics::Gdi::{GetDC, HDC};
use windows::Win32::Graphics::OpenGL::*;
use windows::Win32::System::LibraryLoader::{GetModuleHandleA, GetProcAddress};
use windows::Win32::UI::WindowsAndMessaging::{CreateWindowExW, WINDOW_EX_STYLE, WS_POPUP};

pub struct Wgl {
    _hwnd: HWND,
    _hdc: HDC,
    _ctx: HGLRC,
}

fn proc_address(name: &str) -> *const c_void {
    let c = CString::new(name).unwrap();
    unsafe {
        if let Some(f) = wglGetProcAddress(PCSTR(c.as_ptr() as *const u8)) {
            let v = f as usize;
            if v > 3 && v != usize::MAX {
                return v as *const c_void;
            }
        }
        // OpenGL 1.1 functions come from opengl32.dll itself
        let m = GetModuleHandleA(s!("opengl32.dll")).unwrap_or_default();
        GetProcAddress(m, PCSTR(c.as_ptr() as *const u8)).map(|f| f as *const c_void).unwrap_or(std::ptr::null())
    }
}

impl Wgl {
    /// A context, current on this thread from now on.
    pub fn new() -> Result<Wgl, String> {
        unsafe {
            let hwnd = CreateWindowExW(WINDOW_EX_STYLE(0), w!("STATIC"), w!("rcade-gl"), WS_POPUP, 0, 0, 16, 16, None, None, None, None)
                .map_err(|e| format!("window: {e}"))?;
            let hdc = GetDC(Some(hwnd));
            let pfd = PIXELFORMATDESCRIPTOR {
                nSize: std::mem::size_of::<PIXELFORMATDESCRIPTOR>() as u16,
                nVersion: 1,
                dwFlags: PFD_DRAW_TO_WINDOW | PFD_SUPPORT_OPENGL | PFD_DOUBLEBUFFER,
                iPixelType: PFD_TYPE_RGBA,
                cColorBits: 32,
                cAlphaBits: 8,
                iLayerType: PFD_MAIN_PLANE.0 as u8,
                ..Default::default()
            };
            let fmt = ChoosePixelFormat(hdc, &pfd);
            if fmt == 0 {
                return Err("no pixel format".into());
            }
            SetPixelFormat(hdc, fmt, &pfd).map_err(|e| format!("pixel format: {e}"))?;
            let ctx = wglCreateContext(hdc).map_err(|e| format!("context: {e}"))?;
            wglMakeCurrent(hdc, ctx).map_err(|e| format!("make current: {e}"))?;
            gl::load_with(proc_address);
            if !gl::GenFramebuffers::is_loaded() || !gl::GenVertexArrays::is_loaded() {
                return Err("OpenGL 3 is missing".into());
            }
            Ok(Wgl { _hwnd: hwnd, _hdc: hdc, _ctx: ctx })
        }
    }

    pub fn renderer() -> String {
        unsafe {
            let p = gl::GetString(gl::RENDERER);
            if p.is_null() {
                return "?".into();
            }
            std::ffi::CStr::from_ptr(p as *const _).to_string_lossy().to_string()
        }
    }
}

type OpenDevice = unsafe extern "system" fn(*mut c_void) -> HANDLE;
type Register = unsafe extern "system" fn(HANDLE, *mut c_void, u32, u32, u32) -> HANDLE;
type Unregister = unsafe extern "system" fn(HANDLE, HANDLE) -> i32;
type Lock = unsafe extern "system" fn(HANDLE, i32, *mut HANDLE) -> i32;

pub const WGL_ACCESS_WRITE_DISCARD_NV: u32 = 2;

/// WGL_NV_DX_interop2 on one Direct3D 11 device.
pub struct Interop {
    dev: HANDLE,
    register: Register,
    unregister: Unregister,
    lock: Lock,
    unlock: Lock,
}

impl Interop {
    pub fn open(d3d_device: *mut c_void) -> Result<Interop, String> {
        let f = |n: &str| {
            let p = proc_address(n);
            if p.is_null() { Err(format!("{n} missing (no WGL_NV_DX_interop)")) } else { Ok(p) }
        };
        unsafe {
            let open: OpenDevice = std::mem::transmute(f("wglDXOpenDeviceNV")?);
            let i = Interop {
                dev: HANDLE::default(),
                register: std::mem::transmute(f("wglDXRegisterObjectNV")?),
                unregister: std::mem::transmute(f("wglDXUnregisterObjectNV")?),
                lock: std::mem::transmute(f("wglDXLockObjectsNV")?),
                unlock: std::mem::transmute(f("wglDXUnlockObjectsNV")?),
            };
            let dev = open(d3d_device);
            if dev.is_invalid() || dev.0.is_null() {
                return Err("wglDXOpenDeviceNV failed".into());
            }
            Ok(Interop { dev, ..i })
        }
    }

    /// A Direct3D texture as the GL texture `name`; None if refused.
    pub fn register(&self, texture: *mut c_void, name: u32) -> Option<HANDLE> {
        let h = unsafe { (self.register)(self.dev, texture, name, gl::TEXTURE_2D, WGL_ACCESS_WRITE_DISCARD_NV) };
        (!h.0.is_null()).then_some(h)
    }

    pub fn unregister(&self, obj: HANDLE) {
        unsafe { (self.unregister)(self.dev, obj) };
    }

    pub fn lock(&self, obj: &mut HANDLE) -> bool {
        unsafe { (self.lock)(self.dev, 1, obj) != 0 }
    }

    pub fn unlock(&self, obj: &mut HANDLE) {
        unsafe { (self.unlock)(self.dev, 1, obj) };
    }
}
