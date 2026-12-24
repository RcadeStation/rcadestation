//! libretro's file interface (VFS, version 3), which most cores open their files through
//! (libretro-common's file streams, and `fopen` itself where file_stream_transforms.h
//! renames it). Files are opened as they are; a disc that is still downloading
//! (stream.rs) is read through its stream. Paths are UTF-8, as libretro's are.

use super::stage;
use super::stream::{self, Stream};
use std::ffi::{c_char, c_void, CStr, CString};
use std::fs::{File, OpenOptions};
use std::path::PathBuf;
use std::sync::Arc;

#[repr(C)]
pub struct VfsInterface {
    get_path: unsafe extern "C" fn(*mut c_void) -> *const c_char,
    open: unsafe extern "C" fn(*const c_char, u32, u32) -> *mut c_void,
    close: unsafe extern "C" fn(*mut c_void) -> i32,
    size: unsafe extern "C" fn(*mut c_void) -> i64,
    tell: unsafe extern "C" fn(*mut c_void) -> i64,
    seek: unsafe extern "C" fn(*mut c_void, i64, i32) -> i64,
    read: unsafe extern "C" fn(*mut c_void, *mut c_void, u64) -> i64,
    write: unsafe extern "C" fn(*mut c_void, *const c_void, u64) -> i64,
    flush: unsafe extern "C" fn(*mut c_void) -> i32,
    remove: unsafe extern "C" fn(*const c_char) -> i32,
    rename: unsafe extern "C" fn(*const c_char, *const c_char) -> i32,
    truncate: unsafe extern "C" fn(*mut c_void, i64) -> i64,
    stat: unsafe extern "C" fn(*const c_char, *mut i32) -> i32,
    mkdir: unsafe extern "C" fn(*const c_char) -> i32,
    opendir: unsafe extern "C" fn(*const c_char, bool) -> *mut c_void,
    readdir: unsafe extern "C" fn(*mut c_void) -> bool,
    dirent_get_name: unsafe extern "C" fn(*mut c_void) -> *const c_char,
    dirent_is_dir: unsafe extern "C" fn(*mut c_void) -> bool,
    closedir: unsafe extern "C" fn(*mut c_void) -> i32,
    // v4
    stat_64: unsafe extern "C" fn(*const c_char, *mut i64) -> i32,
}

#[repr(C)]
pub struct VfsInterfaceInfo {
    pub required_interface_version: u32,
    pub iface: *const VfsInterface,
}

pub static VFS: VfsInterface = VfsInterface {
    get_path,
    open,
    close,
    size,
    tell,
    seek,
    read,
    write,
    flush,
    remove,
    rename,
    truncate,
    stat,
    mkdir,
    opendir,
    readdir,
    dirent_get_name,
    dirent_is_dir,
    closedir,
    stat_64,
};

/// Debug builds with RCADE_VFS_LOG set: every open in the app's log.
pub(crate) fn trace(m: impl FnOnce() -> String) {
    if cfg!(debug_assertions) && std::env::var_os("RCADE_VFS_LOG").is_some() {
        crate::config::log(&format!("vfs: {}", m()));
    }
}

struct Handle {
    path: CString,
    file: Option<File>,
    stream: Option<Arc<Stream>>,
    pos: u64,
}

struct Dir {
    iter: std::fs::ReadDir,
    hidden: bool,
    name: CString,
    is_dir: bool,
}

const READ: u32 = 1;
const WRITE: u32 = 2;
const UPDATE_EXISTING: u32 = 4;
const STAT_VALID: i32 = 1;
const STAT_DIR: i32 = 2;

fn path_of(p: *const c_char) -> Option<PathBuf> {
    if p.is_null() {
        return None;
    }
    unsafe { CStr::from_ptr(p) }.to_str().ok().map(PathBuf::from)
}

unsafe fn h<'a>(p: *mut c_void) -> Option<&'a mut Handle> {
    unsafe { (p as *mut Handle).as_mut() }
}

unsafe extern "C" fn get_path(p: *mut c_void) -> *const c_char {
    unsafe { h(p) }.map(|h| h.path.as_ptr()).unwrap_or(std::ptr::null())
}

unsafe extern "C" fn open(path: *const c_char, mode: u32, _hints: u32) -> *mut c_void {
    let _st = stage::at(stage::VFS_OPEN, mode);
    let Some(p) = path_of(path) else { return std::ptr::null_mut() };
    let cpath = unsafe { CStr::from_ptr(path) }.to_owned();
    let rw = mode & 3;
    if rw == READ {
        if let Some(s) = stream::find(&p) {
            trace(|| format!("open {} (streaming)", p.display()));
            return Box::into_raw(Box::new(Handle { path: cpath, file: None, stream: Some(s), pos: 0 })) as *mut c_void;
        }
    }
    let update = mode & UPDATE_EXISTING != 0;
    let mut o = OpenOptions::new();
    match rw {
        READ => o.read(true),
        WRITE if update => o.write(true),
        WRITE => o.write(true).create(true).truncate(true),
        _ if update => o.read(true).write(true),
        _ => o.read(true).write(true).create(true).truncate(true),
    };
    let r = o.open(&p);
    trace(|| format!("open {} mode {mode}: {}", p.display(), if r.is_ok() { "ok" } else { "failed" }));
    match r {
        Ok(f) => Box::into_raw(Box::new(Handle { path: cpath, file: Some(f), stream: None, pos: 0 })) as *mut c_void,
        Err(_) => std::ptr::null_mut(),
    }
}

unsafe extern "C" fn close(p: *mut c_void) -> i32 {
    let _st = stage::at(stage::VFS_OTHER, 3);
    if p.is_null() {
        return -1;
    }
    drop(unsafe { Box::from_raw(p as *mut Handle) });
    0
}

fn len_of(h: &Handle) -> i64 {
    if let Some(s) = &h.stream {
        return s.size as i64;
    }
    h.file.as_ref().and_then(|f| f.metadata().ok()).map(|m| m.len() as i64).unwrap_or(-1)
}

unsafe extern "C" fn size(p: *mut c_void) -> i64 {
    let _st = stage::at(stage::VFS_OTHER, 1);
    unsafe { h(p) }.map(|h| len_of(h)).unwrap_or(-1)
}

unsafe extern "C" fn tell(p: *mut c_void) -> i64 {
    let _st = stage::at(stage::VFS_OTHER, 2);
    unsafe { h(p) }.map(|h| h.pos as i64).unwrap_or(-1)
}

unsafe extern "C" fn seek(p: *mut c_void, off: i64, whence: i32) -> i64 {
    let _st = stage::at(stage::VFS_SEEK, whence as u32);
    let Some(h) = (unsafe { h(p) }) else { return -1 };
    let base = match whence {
        0 => 0,
        1 => h.pos as i64,
        2 => len_of(h),
        _ => return -1,
    };
    let n = base + off;
    if n < 0 {
        return -1;
    }
    h.pos = n as u64;
    // 0, as fseek: libretro.h says "the new position", but RetroArch's own implementation
    // (libretro-common vfs_implementation.c) returns fseek's answer, and the cores' fseek
    // stand-in (rfseek) passes it on: anything else reads as an error
    0
}

unsafe extern "C" fn read(p: *mut c_void, buf: *mut c_void, len: u64) -> i64 {
    let _st = stage::at(stage::VFS_READ, len as u32);
    let Some(h) = (unsafe { h(p) }) else { return -1 };
    if buf.is_null() {
        return -1;
    }
    let out = unsafe { std::slice::from_raw_parts_mut(buf as *mut u8, len as usize) };
    let r = if let Some(s) = &h.stream {
        trace(|| format!("read {} at {} ({:?})", len, h.pos, std::thread::current().id()));
        let r = s.read_at(out, h.pos);
        trace(|| format!("read done {:?}", r.as_ref().map(|n| *n).map_err(|e| e.to_string())));
        r
    } else if let Some(f) = &h.file {
        let mut done = 0;
        loop {
            match stream::pread(f, &mut out[done..], h.pos + done as u64) {
                Ok(0) => break Ok(done),
                Ok(n) => {
                    done += n;
                    if done == out.len() {
                        break Ok(done);
                    }
                }
                Err(e) => break Err(e),
            }
        }
    } else {
        return -1;
    };
    match r {
        Ok(n) => {
            h.pos += n as u64;
            n as i64
        }
        Err(e) => {
            crate::config::log(&format!("vfs: read failed: {e}"));
            -1
        }
    }
}

unsafe extern "C" fn write(p: *mut c_void, buf: *const c_void, len: u64) -> i64 {
    let Some(h) = (unsafe { h(p) }) else { return -1 };
    let Some(f) = &h.file else { return -1 };
    let data = unsafe { std::slice::from_raw_parts(buf as *const u8, len as usize) };
    match stream::pwrite(f, data, h.pos) {
        Ok(()) => {
            h.pos += len;
            len as i64
        }
        Err(_) => -1,
    }
}

unsafe extern "C" fn flush(p: *mut c_void) -> i32 {
    let Some(h) = (unsafe { h(p) }) else { return -1 };
    if let Some(f) = &h.file {
        let _ = f.sync_data();
    }
    0
}

unsafe extern "C" fn remove(path: *const c_char) -> i32 {
    match path_of(path) {
        Some(p) if std::fs::remove_file(&p).is_ok() || std::fs::remove_dir(&p).is_ok() => 0,
        _ => -1,
    }
}

unsafe extern "C" fn rename(from: *const c_char, to: *const c_char) -> i32 {
    match (path_of(from), path_of(to)) {
        (Some(a), Some(b)) if std::fs::rename(&a, &b).is_ok() => 0,
        _ => -1,
    }
}

unsafe extern "C" fn truncate(p: *mut c_void, len: i64) -> i64 {
    let Some(h) = (unsafe { h(p) }) else { return -1 };
    match &h.file {
        Some(f) if f.set_len(len.max(0) as u64).is_ok() => 0,
        _ => -1,
    }
}

unsafe extern "C" fn stat(path: *const c_char, size: *mut i32) -> i32 {
    let _st = stage::at(stage::VFS_OTHER, 4);
    let Some(p) = path_of(path) else { return 0 };
    trace(|| format!("stat {}", p.display()));
    let Ok(m) = std::fs::metadata(&p) else { return 0 };
    if !size.is_null() {
        unsafe { *size = m.len().min(i32::MAX as u64) as i32 };
    }
    STAT_VALID | if m.is_dir() { STAT_DIR } else { 0 }
}

/// v4's stat: the size as 64 bits (a GameCube or Wii disc is past what an i32 holds).
unsafe extern "C" fn stat_64(path: *const c_char, size: *mut i64) -> i32 {
    let _st = stage::at(stage::VFS_OTHER, 4);
    let Some(p) = path_of(path) else { return 0 };
    trace(|| format!("stat64 {}", p.display()));
    let Ok(m) = std::fs::metadata(&p) else { return 0 };
    if !size.is_null() {
        unsafe { *size = m.len().min(i64::MAX as u64) as i64 };
    }
    STAT_VALID | if m.is_dir() { STAT_DIR } else { 0 }
}

unsafe extern "C" fn mkdir(path: *const c_char) -> i32 {
    let Some(p) = path_of(path) else { return -1 };
    if p.is_dir() {
        return -2;
    }
    if std::fs::create_dir(&p).is_ok() {
        0
    } else {
        -1
    }
}

unsafe extern "C" fn opendir(path: *const c_char, hidden: bool) -> *mut c_void {
    let Some(p) = path_of(path) else { return std::ptr::null_mut() };
    match std::fs::read_dir(&p) {
        Ok(iter) => Box::into_raw(Box::new(Dir { iter, hidden, name: CString::default(), is_dir: false })) as *mut c_void,
        Err(_) => std::ptr::null_mut(),
    }
}

unsafe extern "C" fn readdir(d: *mut c_void) -> bool {
    let Some(d) = (unsafe { (d as *mut Dir).as_mut() }) else { return false };
    for e in d.iter.by_ref().flatten() {
        let name = e.file_name().to_string_lossy().to_string();
        if !d.hidden && name.starts_with('.') {
            continue;
        }
        d.is_dir = e.file_type().map(|t| t.is_dir()).unwrap_or(false);
        d.name = CString::new(name).unwrap_or_default();
        return true;
    }
    false
}

unsafe extern "C" fn dirent_get_name(d: *mut c_void) -> *const c_char {
    unsafe { (d as *mut Dir).as_ref() }.map(|d| d.name.as_ptr()).unwrap_or(std::ptr::null())
}

unsafe extern "C" fn dirent_is_dir(d: *mut c_void) -> bool {
    unsafe { (d as *mut Dir).as_ref() }.map(|d| d.is_dir).unwrap_or(false)
}

unsafe extern "C" fn closedir(d: *mut c_void) -> i32 {
    if d.is_null() {
        return -1;
    }
    drop(unsafe { Box::from_raw(d as *mut Dir) });
    0
}
