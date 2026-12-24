//! Games for the standalone emulators (RPCS3, Cemu, xemu) that play while they download.
//!
//! The emulator is a program of its own: it reads its game through the file system, not
//! through the app's file interface as the built-in engine's cores do (engine/vfs.rs). So the
//! game is shown to it as a folder of its own: every file there at its full size at once, and
//! each read served from the pieces already on this PC, a missing piece fetched from the server
//! on the spot (engine/stream.rs: the same streaming as the engine's discs). Meanwhile the rest
//! of the game downloads in the background, file after file, into the same cache place a whole
//! download uses: once every file is here the game no longer needs the folder (the next start
//! plays the files directly, without the network).
//!
//! A file under MIN_STREAM is simply downloaded whole the first time it's read. Linux: FUSE
//! (fusermount3, as AppImages use). Windows: the Cloud Files API (as OneDrive's files that
//! download when opened).

use crate::engine::stream::{self, Stream, MIN_STREAM};
use std::fs::File;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

/// One file of the game: its place in the folder, size, where the server has it, where it's kept here.
#[derive(Clone)]
pub struct VFile {
    pub rel: String,
    pub size: u64,
    pub url: String,
    pub backing: PathBuf,
}

enum Src {
    Plain(File),
    Stream(Arc<Stream>),
}

pub struct Inner {
    pub files: Vec<VFile>,
    token: String,
    srcs: Vec<Mutex<Option<Arc<Src>>>>,
    stop: AtomicBool,
    /// bytes of the game on this PC (for the status line)
    pub here: AtomicU64,
    pub total: u64,
    /// a folder game: its tar stream on the server and the folder its files are kept in here
    /// (the small files come first, all in one stream)
    tar: Option<(String, PathBuf)>,
    /// how long the game waited for small files fetched whole on the spot (ms)
    small_wait_ms: AtomicU64,
}

/// Is every file of the game here already (then it needs no virtual folder)?
pub fn all_here(files: &[VFile]) -> bool {
    files.iter().all(|f| stream::complete(&f.backing, f.size))
}

impl Inner {
    fn new(files: Vec<VFile>, token: String, tar: Option<(String, PathBuf)>) -> Arc<Inner> {
        let total = files.iter().map(|f| f.size).sum();
        let here = files.iter().filter(|f| stream::complete(&f.backing, f.size)).map(|f| f.size).sum();
        let srcs = files.iter().map(|_| Mutex::new(None)).collect();
        Arc::new(Inner { files, token, srcs, stop: AtomicBool::new(false), here: AtomicU64::new(here), total, tar, small_wait_ms: AtomicU64::new(0) })
    }

    /// The file's contents: here already, streamed, or (small) downloaded whole first.
    fn src(&self, i: usize) -> Result<Arc<Src>, String> {
        let mut g = self.srcs[i].lock().unwrap();
        if let Some(s) = &*g {
            return Ok(s.clone());
        }
        let f = &self.files[i];
        let s = if stream::complete(&f.backing, f.size) {
            Src::Plain(File::open(&f.backing).map_err(|e| e.to_string())?)
        } else if f.size < MIN_STREAM {
            let t = std::time::Instant::now();
            stream::note_wait();
            self.download_whole(f)?;
            stream::note_wait();
            self.small_wait_ms.fetch_add(t.elapsed().as_millis() as u64, Ordering::Relaxed);
            self.here.fetch_add(f.size, Ordering::Relaxed);
            Src::Plain(File::open(&f.backing).map_err(|e| e.to_string())?)
        } else {
            Src::Stream(stream::open_with(&f.backing, f.url.clone(), self.token.clone(), f.size, false)?)
        };
        let s = Arc::new(s);
        *g = Some(s.clone());
        Ok(s)
    }

    fn download_whole(&self, f: &VFile) -> Result<(), String> {
        if let Some(d) = f.backing.parent() {
            std::fs::create_dir_all(d).map_err(|e| e.to_string())?;
        }
        let part = f.backing.with_extension(format!("{}rcade-dl", f.backing.extension().map(|e| format!("{}.", e.to_string_lossy())).unwrap_or_default()));
        let (url, token) = (f.url.clone(), self.token.clone());
        let mut tries = 0;
        loop {
            let r: Result<Vec<u8>, String> = tauri::async_runtime::block_on(async {
                let r = crate::net::client().get(&url).bearer_auth(&token).timeout(Duration::from_secs(120)).send().await.map_err(|e| e.to_string())?;
                let r = r.error_for_status().map_err(|e| e.to_string())?;
                Ok(r.bytes().await.map_err(|e| e.to_string())?.to_vec())
            });
            match r {
                Ok(b) if b.len() as u64 == f.size => {
                    std::fs::write(&part, &b).map_err(|e| e.to_string())?;
                    // (a stream's note of missing pieces from an earlier, bigger try)
                    let mut parts = f.backing.as_os_str().to_owned();
                    parts.push(".rcade-parts");
                    let _ = std::fs::remove_file(PathBuf::from(parts));
                    return std::fs::rename(&part, &f.backing).map_err(|e| e.to_string());
                }
                Ok(b) => {
                    if tries >= 4 {
                        return Err(format!("{}: {} of {} bytes", f.rel, b.len(), f.size));
                    }
                }
                Err(e) if tries >= 4 => return Err(format!("{}: {e}", f.rel)),
                Err(_) => {}
            }
            tries += 1;
            std::thread::sleep(Duration::from_millis(500 * tries));
        }
    }

    /// Read `len` bytes of file `i` at `off`.
    pub fn read(&self, i: usize, off: u64, len: usize) -> Result<Vec<u8>, String> {
        let f = &self.files[i];
        if off >= f.size {
            return Ok(vec![]);
        }
        let len = (len as u64).min(f.size - off) as usize;
        let mut buf = vec![0u8; len];
        let n = match &*self.src(i)? {
            Src::Plain(file) => {
                let mut done = 0;
                while done < len {
                    let n = stream::pread(file, &mut buf[done..], off + done as u64).map_err(|e| e.to_string())?;
                    if n == 0 {
                        break;
                    }
                    done += n;
                }
                done
            }
            Src::Stream(s) => s.read_at(&mut buf, off).map_err(|e| e.to_string())?,
        };
        buf.truncate(n);
        Ok(buf)
    }

    /// The rest of the game while it plays: a folder game's small files first, in one stream
    /// (thousands of them: one request each cost a round trip apiece), then the big ones,
    /// the one the game read last first.
    fn fill(self: Arc<Self>) {
        if let Some((url, dest)) = &self.tar {
            let list: Vec<(String, u64)> = self.files.iter().map(|f| (f.rel.clone(), f.size)).collect();
            let t = std::time::Instant::now();
            let r = tauri::async_runtime::block_on(crate::tree::fetch_small(&crate::net::client(), url, &self.token, dest, &list, MIN_STREAM, &self.stop,
                |n| { self.here.fetch_add(n, Ordering::Relaxed); }));
            let small = list.iter().filter(|f| f.1 < MIN_STREAM).count();
            crate::config::log(&format!("vdisk: {small} small files in {:.1} s{}", t.elapsed().as_secs_f32(), r.err().map(|e| format!(" ({e})")).unwrap_or_default()));
        }
        loop {
            if self.stop.load(Ordering::SeqCst) {
                return;
            }
            // the file the game is reading, else the first one still missing
            let mut pick = None;
            let mut best = 0u64;
            for (i, f) in self.files.iter().enumerate() {
                if f.size < MIN_STREAM && self.tar.is_some() && stream::complete(&f.backing, f.size) {
                    continue;
                }
                let t = match self.srcs[i].lock().unwrap().as_deref() {
                    Some(Src::Stream(st)) if st.is_complete() => continue,
                    Some(Src::Plain(_)) => continue,
                    Some(Src::Stream(st)) => st.touched_ms(),
                    None if stream::complete(&f.backing, f.size) => continue,
                    None => 0,
                };
                if pick.is_none() || t > best {
                    pick = Some(i);
                    best = t;
                }
            }
            let Some(i) = pick else { break };
            if !self.fill_one(i) {
                break;
            }
        }
        if !self.stop.load(Ordering::SeqCst) {
            crate::config::log(&format!("vdisk: the whole game is here now ({} files)", self.files.len()));
        }
    }

    /// Up to 8 steps of file `i` (64 MB), so a file the game moves on to is picked up soon.
    /// False once it couldn't be filled (given up on).
    fn fill_one(&self, i: usize) -> bool {
        let f = &self.files[i];
        let mut fails = 0;
        let mut steps = 0;
        loop {
            if self.stop.load(Ordering::SeqCst) || steps >= 8 {
                return true;
            }
            steps += 1;
            let r = self.src(i).and_then(|s| match &*s {
                Src::Plain(_) => Ok(false),
                Src::Stream(st) => {
                    let more = st.fill_step()?;
                    if !more {
                        self.here.fetch_add(f.size, Ordering::Relaxed);
                    }
                    Ok(more)
                }
            });
            match r {
                Ok(true) => {}
                Ok(false) => return true,
                Err(e) => {
                    fails += 1;
                    if fails > 20 {
                        crate::config::log(&format!("vdisk: gave up filling {} in the background ({e})", f.rel));
                        return false;
                    }
                    std::thread::sleep(Duration::from_secs(2));
                }
            }
        }
    }
}

/// A game shown as a folder while it plays; the folder goes when this is dropped.
pub struct Mounted {
    pub inner: Arc<Inner>,
    pub root: PathBuf,
    #[cfg(target_os = "linux")]
    session: Option<fuser::BackgroundSession>,
    #[cfg(windows)]
    session: Option<cfwin::Session>,
}

impl Drop for Mounted {
    fn drop(&mut self) {
        self.inner.stop.store(true, Ordering::SeqCst);
        // (unmounts)
        self.session.take();
        stream::stop_all();
        crate::config::log(&format!("vdisk: {} closed ({} of {} MB here; the game waited {:.1} s on the server for big files, {:.1} s for small ones)", self.root.display(),
            self.inner.here.load(Ordering::Relaxed) >> 20, self.inner.total >> 20,
            stream::WAITED_MS.load(Ordering::Relaxed) as f32 / 1000.0, self.inner.small_wait_ms.load(Ordering::Relaxed) as f32 / 1000.0));
    }
}

/// Show `files` as a folder at `root` (made empty if needed) and start the background download.
pub fn mount(files: Vec<VFile>, token: String, root: &Path, tar: Option<(String, PathBuf)>) -> Result<Mounted, String> {
    let inner = Inner::new(files, token, tar);
    let session = platform::mount(inner.clone(), root)?;
    let i2 = inner.clone();
    std::thread::Builder::new().name("vdisk-fill".into()).spawn(move || i2.fill()).map_err(|e| e.to_string())?;
    crate::config::log(&format!("vdisk: {} shows {} file(s), {} of {} MB here", root.display(), inner.files.len(),
        inner.here.load(Ordering::Relaxed) >> 20, inner.total >> 20));
    Ok(Mounted { inner, root: root.to_path_buf(), session: Some(session) })
}

/// Can this PC show a game as a folder? (Linux: FUSE's fusermount3 and /dev/fuse.)
pub fn available() -> bool {
    platform::available()
}

#[cfg(target_os = "linux")]
mod platform {
    use super::Inner;
    use fuser::{FileAttr, FileType, Filesystem, MountOption, ReplyAttr, ReplyData, ReplyDirectory, ReplyEntry, ReplyOpen, Request};
    use std::collections::BTreeMap;
    use std::ffi::{OsStr, OsString};
    use std::path::Path;
    use std::sync::Arc;
    use std::time::{Duration, SystemTime};

    const TTL: Duration = Duration::from_secs(3600);

    enum Kind {
        Dir(BTreeMap<OsString, u64>),
        File(usize),
    }
    struct Node {
        parent: u64,
        kind: Kind,
    }

    struct Fs {
        inner: Arc<Inner>,
        nodes: Vec<Node>, // inode n is nodes[n - 1]; 1 is the root
        uid: u32,
        gid: u32,
    }

    impl Fs {
        fn new(inner: Arc<Inner>) -> Fs {
            let mut nodes = vec![Node { parent: 1, kind: Kind::Dir(BTreeMap::new()) }];
            for (i, f) in inner.files.iter().enumerate() {
                let parts: Vec<&str> = f.rel.split(['/', '\\']).filter(|p| !p.is_empty() && *p != ".").collect();
                let mut dir = 1u64;
                for (k, part) in parts.iter().enumerate() {
                    let last = k + 1 == parts.len();
                    let name = OsString::from(part);
                    let found = match &nodes[dir as usize - 1].kind {
                        Kind::Dir(c) => c.get(&name).copied(),
                        Kind::File(_) => None,
                    };
                    let ino = match found {
                        Some(n) => n,
                        None => {
                            nodes.push(Node { parent: dir, kind: if last { Kind::File(i) } else { Kind::Dir(BTreeMap::new()) } });
                            let n = nodes.len() as u64;
                            if let Kind::Dir(c) = &mut nodes[dir as usize - 1].kind {
                                c.insert(name, n);
                            }
                            n
                        }
                    };
                    dir = ino;
                }
            }
            let (uid, gid) = unsafe { (libc::getuid(), libc::getgid()) };
            Fs { inner, nodes, uid, gid }
        }

        fn attr(&self, ino: u64) -> Option<FileAttr> {
            let n = self.nodes.get(ino as usize - 1)?;
            let (kind, size, perm, nlink) = match &n.kind {
                Kind::Dir(_) => (FileType::Directory, 0, 0o555, 2),
                Kind::File(i) => (FileType::RegularFile, self.inner.files[*i].size, 0o444, 1),
            };
            let t = SystemTime::UNIX_EPOCH + Duration::from_secs(1_700_000_000);
            Some(FileAttr {
                ino, size, blocks: size.div_ceil(512), atime: t, mtime: t, ctime: t, crtime: t, kind, perm, nlink,
                uid: self.uid, gid: self.gid, rdev: 0, blksize: 65536, flags: 0,
            })
        }
    }

    impl Filesystem for Fs {
        fn lookup(&mut self, _req: &Request<'_>, parent: u64, name: &OsStr, reply: ReplyEntry) {
            let found = match self.nodes.get(parent as usize - 1).map(|n| &n.kind) {
                Some(Kind::Dir(c)) => c.get(name).copied(),
                _ => None,
            };
            match found.and_then(|n| self.attr(n)) {
                Some(a) => reply.entry(&TTL, &a, 0),
                None => reply.error(libc::ENOENT),
            }
        }

        fn getattr(&mut self, _req: &Request<'_>, ino: u64, _fh: Option<u64>, reply: ReplyAttr) {
            match self.attr(ino) {
                Some(a) => reply.attr(&TTL, &a),
                None => reply.error(libc::ENOENT),
            }
        }

        fn open(&mut self, _req: &Request<'_>, ino: u64, flags: i32, reply: ReplyOpen) {
            if flags & libc::O_ACCMODE != libc::O_RDONLY {
                return reply.error(libc::EROFS);
            }
            match self.nodes.get(ino as usize - 1).map(|n| &n.kind) {
                // (the kernel may keep what it read: the files never change)
                Some(Kind::File(_)) => reply.opened(0, fuser::consts::FOPEN_KEEP_CACHE),
                _ => reply.error(libc::EISDIR),
            }
        }

        #[allow(clippy::too_many_arguments)]
        fn read(&mut self, _req: &Request<'_>, ino: u64, _fh: u64, offset: i64, size: u32, _flags: i32, _lock: Option<u64>, reply: ReplyData) {
            let Some(Kind::File(i)) = self.nodes.get(ino as usize - 1).map(|n| &n.kind) else { return reply.error(libc::ENOENT) };
            let (i, inner) = (*i, self.inner.clone());
            // a read can wait on the server: never hold up the others
            std::thread::spawn(move || match inner.read(i, offset.max(0) as u64, size as usize) {
                Ok(b) => reply.data(&b),
                Err(e) => {
                    crate::config::log(&format!("vdisk: a read of {} failed ({e})", inner.files[i].rel));
                    reply.error(libc::EIO)
                }
            });
        }

        fn readdir(&mut self, _req: &Request<'_>, ino: u64, _fh: u64, offset: i64, mut reply: ReplyDirectory) {
            let Some(n) = self.nodes.get(ino as usize - 1) else { return reply.error(libc::ENOENT) };
            let Kind::Dir(c) = &n.kind else { return reply.error(libc::ENOTDIR) };
            let mut all: Vec<(u64, FileType, OsString)> = vec![(ino, FileType::Directory, ".".into()), (n.parent, FileType::Directory, "..".into())];
            for (name, &child) in c {
                let kind = match self.nodes[child as usize - 1].kind {
                    Kind::Dir(_) => FileType::Directory,
                    Kind::File(_) => FileType::RegularFile,
                };
                all.push((child, kind, name.clone()));
            }
            for (k, (child, kind, name)) in all.into_iter().enumerate().skip(offset.max(0) as usize) {
                if reply.add(child, (k + 1) as i64, kind, name) {
                    break;
                }
            }
            reply.ok();
        }
    }

    pub fn available() -> bool {
        Path::new("/dev/fuse").exists()
            && ["/usr/bin/fusermount3", "/bin/fusermount3", "/usr/local/bin/fusermount3", "/usr/bin/fusermount", "/bin/fusermount"].iter().any(|p| Path::new(p).exists())
    }

    pub fn mount(inner: Arc<Inner>, root: &Path) -> Result<fuser::BackgroundSession, String> {
        // a folder left mounted by an app that didn't close properly
        for t in ["fusermount3", "fusermount"] {
            if std::process::Command::new(t).arg("-u").arg("-z").arg(root).stderr(std::process::Stdio::null()).status().map(|s| s.success()).unwrap_or(false) {
                break;
            }
        }
        std::fs::create_dir_all(root).map_err(|e| e.to_string())?;
        let opts = [MountOption::RO, MountOption::FSName("rcadestation".into()), MountOption::NoAtime];
        fuser::spawn_mount2(Fs::new(inner), root, &opts).map_err(|e| format!("Couldn't show the game as a folder ({e})"))
    }
}

#[cfg(windows)]
mod platform {
    pub fn available() -> bool {
        super::cfwin::available()
    }
    pub fn mount(inner: std::sync::Arc<super::Inner>, root: &std::path::Path) -> Result<super::cfwin::Session, String> {
        super::cfwin::mount(inner, root)
    }
}

#[cfg(windows)]
mod cfwin {
    //! Windows: the Cloud Files API (cldapi, Windows 10 1709+, as OneDrive). The folder is a
    //! "sync root" whose files are placeholders at their full size; a read of a part not
    //! there makes Windows ask us for it (FETCH_DATA), served from Inner. Streaming
    //! hydration: Windows doesn't keep a second copy of what it read (the cache has it).
    use super::Inner;
    use std::collections::{BTreeMap, BTreeSet};
    use std::ffi::OsStr;
    use std::os::windows::ffi::OsStrExt;
    use std::path::{Path, PathBuf};
    use std::sync::Arc;
    use windows_sys::core::GUID;
    use windows_sys::Win32::Storage::CloudFilters::*;
    use windows_sys::Win32::Storage::FileSystem::{FILE_ATTRIBUTE_DIRECTORY, FILE_ATTRIBUTE_NORMAL, FILE_BASIC_INFO};

    // (this app's provider id: any fixed GUID)
    const PROVIDER: GUID = GUID { data1: 0x7c0a3f2e, data2: 0x51d4, data3: 0x4b8e, data4: [0x9a, 0x61, 0x2f, 0x3e, 0x88, 0x14, 0xc7, 0x5d] };
    const STATUS_UNSUCCESSFUL: i32 = 0xC0000001u32 as i32;

    fn w(s: &OsStr) -> Vec<u16> {
        s.encode_wide().chain([0]).collect()
    }

    /// A folder name Windows takes (as tree::below makes them).
    fn clean(part: &str) -> String {
        part.chars().map(|c| if "<>:\"|?*".contains(c) || c.is_control() { '_' } else { c }).collect()
    }

    pub struct Session {
        key: CF_CONNECTION_KEY,
        root: PathBuf,
        ctx: *mut Arc<Inner>,
    }
    unsafe impl Send for Session {}

    impl Drop for Session {
        fn drop(&mut self) {
            unsafe {
                CfDisconnectSyncRoot(self.key);
                CfUnregisterSyncRoot(w(self.root.as_os_str()).as_ptr());
                drop(Box::from_raw(self.ctx));
            }
            let _ = std::fs::remove_dir_all(&self.root);
        }
    }

    pub fn available() -> bool {
        true
    }

    fn hr(what: &str, r: i32) -> Result<(), String> {
        if r < 0 {
            Err(format!("Couldn't show the game as a folder ({what}: 0x{:08x})", r as u32))
        } else {
            Ok(())
        }
    }

    pub fn mount(inner: Arc<Inner>, root: &Path) -> Result<Session, String> {
        let wroot = w(root.as_os_str());
        // a folder left by an app that didn't close properly
        unsafe { CfUnregisterSyncRoot(wroot.as_ptr()) };
        let _ = std::fs::remove_dir_all(root);
        std::fs::create_dir_all(root).map_err(|e| e.to_string())?;
        let name = w(OsStr::new("RcadeStation"));
        let ver = w(OsStr::new("1"));
        let id = b"rcadestation";
        let reg = CF_SYNC_REGISTRATION {
            StructSize: std::mem::size_of::<CF_SYNC_REGISTRATION>() as u32,
            ProviderName: name.as_ptr(),
            ProviderVersion: ver.as_ptr(),
            SyncRootIdentity: id.as_ptr().cast(),
            SyncRootIdentityLength: id.len() as u32,
            FileIdentity: std::ptr::null(),
            FileIdentityLength: 0,
            ProviderId: PROVIDER,
        };
        let pol = CF_SYNC_POLICIES {
            StructSize: std::mem::size_of::<CF_SYNC_POLICIES>() as u32,
            Hydration: CF_HYDRATION_POLICY { Primary: CF_HYDRATION_POLICY_PROGRESSIVE, Modifier: CF_HYDRATION_POLICY_MODIFIER_NONE },
            Population: CF_POPULATION_POLICY { Primary: CF_POPULATION_POLICY_ALWAYS_FULL, Modifier: CF_POPULATION_POLICY_MODIFIER_NONE },
            InSync: CF_INSYNC_POLICY_NONE,
            HardLink: CF_HARDLINK_POLICY_NONE,
            PlaceholderManagement: 0,
        };
        hr("register", unsafe { CfRegisterSyncRoot(wroot.as_ptr(), &reg, &pol, CF_REGISTER_FLAG_NONE) })?;

        // the placeholders, a folder at a time (parents first)
        let mut dirs: BTreeSet<Vec<String>> = BTreeSet::new();
        let mut files: BTreeMap<Vec<String>, Vec<(String, usize)>> = BTreeMap::new();
        for (i, f) in inner.files.iter().enumerate() {
            let parts: Vec<String> = f.rel.split(['/', '\\']).filter(|p| !p.is_empty() && *p != ".").map(clean).collect();
            let Some((last, parent)) = parts.split_last() else { continue };
            for k in 1..=parent.len() {
                dirs.insert(parent[..k].to_vec());
            }
            files.entry(parent.to_vec()).or_default().push((last.clone(), i));
        }
        let t = 133_000_000_000_000_000i64; // (2022, as FILETIME)
        let basic = |attr: u32| FILE_BASIC_INFO { CreationTime: t, LastAccessTime: t, LastWriteTime: t, ChangeTime: t, FileAttributes: attr };
        let dir_id = u64::MAX.to_le_bytes();
        let mut by_parent: BTreeMap<Vec<String>, Vec<String>> = BTreeMap::new();
        for d in &dirs {
            let (last, parent) = d.split_last().unwrap();
            by_parent.entry(parent.to_vec()).or_default().push(last.clone());
        }
        let mut order: Vec<&Vec<String>> = by_parent.keys().collect();
        order.sort_by_key(|p| p.len());
        for parent in order {
            let base: PathBuf = parent.iter().fold(root.to_path_buf(), |p, s| p.join(s));
            let names: Vec<Vec<u16>> = by_parent[parent].iter().map(|n| w(OsStr::new(n))).collect();
            let mut infos: Vec<CF_PLACEHOLDER_CREATE_INFO> = names
                .iter()
                .map(|n| CF_PLACEHOLDER_CREATE_INFO {
                    RelativeFileName: n.as_ptr(),
                    FsMetadata: CF_FS_METADATA { BasicInfo: basic(FILE_ATTRIBUTE_DIRECTORY), FileSize: 0 },
                    FileIdentity: dir_id.as_ptr().cast(),
                    FileIdentityLength: 8,
                    Flags: CF_PLACEHOLDER_CREATE_FLAG_DISABLE_ON_DEMAND_POPULATION | CF_PLACEHOLDER_CREATE_FLAG_MARK_IN_SYNC,
                    Result: 0,
                    CreateUsn: 0,
                })
                .collect();
            let mut done = 0u32;
            hr("folders", unsafe { CfCreatePlaceholders(w(base.as_os_str()).as_ptr(), infos.as_mut_ptr(), infos.len() as u32, CF_CREATE_FLAG_NONE, &mut done) })?;
        }
        for (parent, list) in &files {
            let base: PathBuf = parent.iter().fold(root.to_path_buf(), |p, s| p.join(s));
            let names: Vec<Vec<u16>> = list.iter().map(|(n, _)| w(OsStr::new(n))).collect();
            let ids: Vec<[u8; 8]> = list.iter().map(|(_, i)| (*i as u64).to_le_bytes()).collect();
            for (chunk_names, chunk_ids) in names.chunks(512).zip(ids.chunks(512)) {
                let mut infos: Vec<CF_PLACEHOLDER_CREATE_INFO> = chunk_names
                    .iter()
                    .zip(chunk_ids)
                    .map(|(n, id)| {
                        let i = u64::from_le_bytes(*id) as usize;
                        CF_PLACEHOLDER_CREATE_INFO {
                            RelativeFileName: n.as_ptr(),
                            FsMetadata: CF_FS_METADATA { BasicInfo: basic(FILE_ATTRIBUTE_NORMAL), FileSize: inner.files[i].size as i64 },
                            FileIdentity: id.as_ptr().cast(),
                            FileIdentityLength: 8,
                            Flags: CF_PLACEHOLDER_CREATE_FLAG_MARK_IN_SYNC,
                            Result: 0,
                            CreateUsn: 0,
                        }
                    })
                    .collect();
                let mut done = 0u32;
                hr("files", unsafe { CfCreatePlaceholders(w(base.as_os_str()).as_ptr(), infos.as_mut_ptr(), infos.len() as u32, CF_CREATE_FLAG_NONE, &mut done) })?;
            }
        }

        let table = [
            CF_CALLBACK_REGISTRATION { Type: CF_CALLBACK_TYPE_FETCH_DATA, Callback: Some(fetch) },
            CF_CALLBACK_REGISTRATION { Type: CF_CALLBACK_TYPE_NONE, Callback: None },
        ];
        let ctx = Box::into_raw(Box::new(inner));
        let mut key: CF_CONNECTION_KEY = 0;
        if let Err(e) = hr("connect", unsafe { CfConnectSyncRoot(wroot.as_ptr(), table.as_ptr(), ctx as *const _, CF_CONNECT_FLAG_REQUIRE_PROCESS_INFO, &mut key) }) {
            unsafe {
                drop(Box::from_raw(ctx));
                CfUnregisterSyncRoot(wroot.as_ptr());
            }
            return Err(e);
        }
        Ok(Session { key, root: root.to_path_buf(), ctx })
    }

    fn transfer(info: &CF_CALLBACK_INFO, off: u64, data: &[u8], status: i32) -> i32 {
        let op = CF_OPERATION_INFO {
            StructSize: std::mem::size_of::<CF_OPERATION_INFO>() as u32,
            Type: CF_OPERATION_TYPE_TRANSFER_DATA,
            ConnectionKey: info.ConnectionKey,
            TransferKey: info.TransferKey,
            CorrelationVector: std::ptr::null(),
            SyncStatus: std::ptr::null(),
            RequestKey: info.RequestKey,
        };
        let mut p: CF_OPERATION_PARAMETERS = unsafe { std::mem::zeroed() };
        p.ParamSize = (std::mem::offset_of!(CF_OPERATION_PARAMETERS, Anonymous) + std::mem::size_of::<CF_OPERATION_PARAMETERS_0_0>()) as u32;
        p.Anonymous.TransferData = CF_OPERATION_PARAMETERS_0_0 {
            Flags: 0,
            CompletionStatus: status,
            Buffer: data.as_ptr().cast(),
            Offset: off as i64,
            Length: data.len() as i64,
        };
        unsafe { CfExecute(&op, &mut p) }
    }

    /// Windows wants bytes of a placeholder: read them (from here, or the server) and hand them over.
    unsafe extern "system" fn fetch(info: *const CF_CALLBACK_INFO, params: *const CF_CALLBACK_PARAMETERS) {
        let info = &*info;
        let inner = &*(info.CallbackContext as *const Arc<Inner>);
        if info.FileIdentityLength != 8 || info.FileIdentity.is_null() {
            return;
        }
        let i = u64::from_le_bytes(*(info.FileIdentity as *const [u8; 8])) as usize;
        let Some(f) = inner.files.get(i) else { return };
        let fd = (*params).Anonymous.FetchData;
        static SEEN: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
        if SEEN.fetch_add(1, std::sync::atomic::Ordering::Relaxed) < 20 {
            let who = if info.ProcessInfo.is_null() || (*info.ProcessInfo).ImagePath.is_null() {
                String::from("?")
            } else {
                let p = (*info.ProcessInfo).ImagePath;
                let n = (0..).take_while(|&k| *p.add(k) != 0).count();
                String::from_utf16_lossy(std::slice::from_raw_parts(p, n))
            };
            crate::config::log(&format!("vdisk: {who} asks for {} at {} ({} bytes, optional {} at {})", f.rel, fd.RequiredFileOffset, fd.RequiredLength, fd.OptionalLength, fd.OptionalFileOffset));
        }
        let mut off = fd.RequiredFileOffset.max(0) as u64;
        let end = (off + fd.RequiredLength.max(0) as u64).min(f.size);
        while off < end {
            // whole 4 KB pages, except at the file's end
            let mut len = (end - off).min(1 << 20);
            if off + len < f.size {
                len = len.div_ceil(4096) * 4096;
                len = len.min(f.size - off);
            }
            let t0 = std::time::Instant::now();
            match inner.read(i, off, len as usize) {
                Ok(b) if !b.is_empty() => {
                    let t1 = t0.elapsed();
                    let r = transfer(info, off, &b, 0);
                    static N: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
                    if N.fetch_add(1, std::sync::atomic::Ordering::Relaxed) < 12 {
                        crate::config::log(&format!("vdisk: gave Windows {} at {off}: {} bytes (read {:.2} s, handed over 0x{:08x} in {:.2} s)", f.rel, b.len(), t1.as_secs_f32(), r as u32, (t0.elapsed() - t1).as_secs_f32()));
                    }
                    if r < 0 {
                        crate::config::log(&format!("vdisk: handing {} at {off} to Windows failed (0x{:08x})", f.rel, r as u32));
                        return;
                    }
                    off += b.len() as u64;
                }
                r => {
                    if let Err(e) = r {
                        crate::config::log(&format!("vdisk: a read of {} failed ({e})", f.rel));
                    }
                    transfer(info, off, &[], STATUS_UNSUCCESSFUL);
                    return;
                }
            }
        }
    }
}
