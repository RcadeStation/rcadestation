//! Disc images that play while they download: the browser's discStream.js, natively.
//!
//! A disc not on this computer yet is made at its full size, empty, and handed to the core
//! like any file (the core reads it through our file interface, vfs.rs). Each read is served
//! from the pieces already here; a missing piece is fetched from the server on the spot (a
//! byte-range request): the 64 KB around it, twice as much each time the game keeps reading
//! straight on, up to 256 KB. Meanwhile the rest of the disc downloads in the background,
//! from where the game reads last, so later reads rarely wait. Which pieces are here is kept
//! beside the disc (`<disc>.rcade-parts`), so a disc half-fetched when the game stopped
//! carries on next time; once every piece is here that file goes and the disc is an ordinary
//! cached file (the next start needs no network).

use std::fs::{File, OpenOptions};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

const SUB: u64 = 64 << 10; // the smallest piece
const CHUNK: u64 = 1 << 20; // what the background fetches, two at a time
const BATCH: u64 = 2;
// A read the game waits on: each request to the server costs ~15-60 ms however small it is
// (LAN; more over the internet), so a miss fetches at least 1 MB and, while the game reads
// straight on, up to 8 MB, and the next window is fetched ahead before the game asks for it.
const MIN_WIN: u64 = 16; // pieces (1 MB)
const MAX_WIN: u64 = 128; // pieces (8 MB)
/// Smaller discs simply download (the browser's MIN_STREAM).
pub const MIN_STREAM: u64 = 24 << 20;

/// Should this file stream? A disc image (CHD, ISO, CSO) of at least MIN_STREAM.
pub fn streamable(name: &str, size: u64) -> bool {
    let n = name.to_ascii_lowercase();
    // (and the GameCube and Wii formats Dolphin reads, all through the app's file interface)
    size >= MIN_STREAM
        && [".chd", ".iso", ".cso", ".gcm", ".wbfs", ".rvz", ".gcz", ".ciso", ".wia"].iter().any(|e| n.ends_with(e))
}

fn parts_path(p: &Path) -> PathBuf {
    let mut s = p.as_os_str().to_owned();
    s.push(".rcade-parts");
    PathBuf::from(s)
}

/// Is a disc here in full (its size right, no pieces still missing)?
pub fn complete(p: &Path, size: u64) -> bool {
    std::fs::metadata(p).map(|m| m.len() == size).unwrap_or(false) && !parts_path(p).exists()
}

pub struct Stream {
    pub path: PathBuf,
    url: String,
    token: String,
    pub size: u64,
    file: File,
    have: Mutex<Vec<bool>>,
    missing: AtomicU64,
    /// where the game read last, and where its last read ended (reading straight on?)
    last: AtomicU64,
    next: AtomicU64,
    win: AtomicU64,
    /// when the game last read this disc (the background fills the disc in play first)
    touched: AtomicU64,
    stop: AtomicBool,
    saved: Mutex<Instant>,
    /// a fetch ahead of the game is on its way
    ahead: AtomicBool,
    /// when it was opened, and the 1 MB pieces the game read in its first minutes, in order
    /// (the boot list reported to the server when the game ends: backend fastpath.py)
    opened: Instant,
    reads: Mutex<(Vec<u32>, std::collections::HashSet<u32>)>,
}

/// How long after a file opens its reads count as the game starting (the boot list).
const BOOT_SECS: u64 = 180;
const BOOT_MAX: usize = 4096;
/// Boot lists being fetched: the background fill waits for them (they're what the game needs next).
static PLANNING: AtomicU64 = AtomicU64::new(0);

static STREAMS: Mutex<Vec<Arc<Stream>>> = Mutex::new(Vec::new());
/// how long games waited on the server for streamed pieces, all together (ms; for the log)
pub static WAITED_MS: AtomicU64 = AtomicU64::new(0);
/// when a game last waited on the server (now_ms): the background downloads give way meanwhile
static LAST_WAIT: AtomicU64 = AtomicU64::new(0);

/// A game waited on the server within the last second: background downloads hold off,
/// so the server and the line are the game's (they compete with it otherwise).
pub fn game_waiting() -> bool {
    now_ms().saturating_sub(LAST_WAIT.load(Ordering::Relaxed)) < 1000
}

pub fn note_wait() {
    LAST_WAIT.store(now_ms(), Ordering::Relaxed);
}
static CLOCK: std::sync::OnceLock<Instant> = std::sync::OnceLock::new();
fn now_ms() -> u64 {
    CLOCK.get_or_init(Instant::now).elapsed().as_millis() as u64 + 1
}

fn canon(p: &Path) -> PathBuf {
    std::fs::canonicalize(p).unwrap_or_else(|_| p.to_path_buf())
}

/// The stream behind a file the core opens, if it is one.
pub fn find(p: &Path) -> Option<Arc<Stream>> {
    let c = canon(p);
    STREAMS.lock().unwrap().iter().find(|s| s.path == c).cloned()
}

/// Start streaming `path` (made at `size`, or carried on from where it stopped) from `url`.
pub fn open(path: &Path, url: String, token: String, size: u64) -> Result<Arc<Stream>, String> {
    open_with(path, url, token, size, true)
}

/// The same, `log` false for one of a folder game's many files (vdisk.rs).
pub fn open_with(path: &Path, url: String, token: String, size: u64, log: bool) -> Result<Arc<Stream>, String> {
    if let Some(d) = path.parent() {
        std::fs::create_dir_all(d).map_err(|e| e.to_string())?;
    }
    let n = size.div_ceil(SUB) as usize;
    let parts = parts_path(path);
    let mut have = vec![false; n];
    let resume = path.exists() && std::fs::metadata(path).map(|m| m.len() == size).unwrap_or(false);
    if resume {
        if let Ok(b) = std::fs::read(&parts) {
            if b.len() == n {
                have = b.iter().map(|&x| x != 0).collect();
            }
        }
    }
    let file = OpenOptions::new().read(true).write(true).create(true).truncate(false).open(path).map_err(|e| e.to_string())?;
    file.set_len(size).map_err(|e| e.to_string())?;
    let missing = have.iter().filter(|h| !**h).count() as u64;
    let st = Arc::new(Stream {
        path: canon(path),
        url,
        token,
        size,
        file,
        have: Mutex::new(have),
        missing: AtomicU64::new(missing),
        last: AtomicU64::new(0),
        next: AtomicU64::new(u64::MAX),
        win: AtomicU64::new(1),
        touched: AtomicU64::new(0),
        stop: AtomicBool::new(false),
        saved: Mutex::new(Instant::now()),
        ahead: AtomicBool::new(false),
        opened: Instant::now(),
        reads: Mutex::new((vec![], Default::default())),
    });
    st.save(true);
    if log { crate::config::log(&format!(
        "stream: {} ({} MB, {} MB here)",
        path.display(),
        size >> 20,
        ((n as u64 - missing) * SUB).min(size) >> 20
    )); }
    STREAMS.lock().unwrap().push(st.clone());
    if missing > 0 {
        let s2 = st.clone();
        std::thread::Builder::new().name("boot-list".into()).spawn(move || s2.fetch_boot_list()).ok();
    }
    Ok(st)
}

/// The server, game and file of a stream's URL: (".../api/games/12/", 12, "rom/x.iso").
fn url_parts(url: &str) -> Option<(String, u64, String)> {
    let i = url.find("/api/games/")?;
    let rest = &url[i + 11..];
    let slash = rest.find('/')?;
    let gid: u64 = rest[..slash].parse().ok()?;
    let key = rest[slash + 1..].split(['?', '#']).next()?.to_string();
    Some((url[..i].to_string(), gid, key))
}

/// A game's boot lists from the server, fetched once for all its files.
fn boot_lists(base: &str, gid: u64, token: &str) -> std::collections::HashMap<String, Vec<u32>> {
    use std::collections::HashMap;
    static CACHE: Mutex<Option<(u64, Instant, HashMap<String, Vec<u32>>)>> = Mutex::new(None);
    static FETCH: Mutex<()> = Mutex::new(());
    let _one = FETCH.lock().unwrap();
    if let Some((g, t, m)) = CACHE.lock().unwrap().as_ref() {
        if *g == gid && t.elapsed() < Duration::from_secs(120) {
            return m.clone();
        }
    }
    #[derive(serde::Deserialize)]
    struct Lists {
        files: HashMap<String, Vec<u32>>,
    }
    let (url, token) = (format!("{base}/api/games/{gid}/readmap"), token.to_string());
    let m = tauri::async_runtime::block_on(async move {
        let r = crate::net::data_client().get(&url).bearer_auth(&token).timeout(Duration::from_secs(10)).send().await.ok()?;
        if !r.status().is_success() {
            return None;
        }
        r.json::<Lists>().await.ok().map(|l| l.files)
    })
    .unwrap_or_default();
    *CACHE.lock().unwrap() = Some((gid, Instant::now(), m.clone()));
    m
}

/// A core that reads its files itself, not through our file interface, would see the
/// missing pieces as zeros: every disc is fetched in full first.
pub fn fill_all_now() -> Result<(), String> {
    let all: Vec<_> = STREAMS.lock().unwrap().clone();
    for s in all {
        s.fill_all()?;
    }
    Ok(())
}

/// The game stopped: the background fetching ends, and what is here is noted for next time.
pub fn stop_all() {
    let all: Vec<_> = std::mem::take(&mut *STREAMS.lock().unwrap());
    for s in all {
        s.stop.store(true, Ordering::SeqCst);
        s.save(true);
        s.report_boot_list();
    }
}

/// Fill the discs in the background (one thread for all of them): the disc the game read
/// most recently first, from where it read last.
pub fn start_background() {
    std::thread::Builder::new()
        .name("disc-stream".into())
        .spawn(|| loop {
            let pick = {
                let all = STREAMS.lock().unwrap();
                // (none read yet: the first, which is disc 1)
                all.iter()
                    .enumerate()
                    .filter(|(_, s)| !s.stop.load(Ordering::SeqCst) && s.missing.load(Ordering::SeqCst) > 0)
                    .max_by_key(|(i, s)| (s.touched.load(Ordering::SeqCst), std::cmp::Reverse(*i)))
                    .map(|(_, s)| s.clone())
            };
            let Some(s) = pick else { return };
            if game_waiting() || PLANNING.load(Ordering::SeqCst) > 0 {
                std::thread::sleep(Duration::from_millis(100));
                continue;
            }
            if let Some(c) = s.next_chunk() {
                let from = c * CHUNK;
                let to = (from + CHUNK * BATCH).min(s.size);
                if s.fetch(from, to).is_err() {
                    std::thread::sleep(Duration::from_secs(2));
                }
            }
        })
        .ok();
}

impl Stream {
    fn save(&self, force: bool) {
        let mut t = self.saved.lock().unwrap();
        if !force && t.elapsed() < Duration::from_secs(3) {
            return;
        }
        *t = Instant::now();
        let parts = parts_path(&self.path);
        if self.missing.load(Ordering::SeqCst) == 0 {
            let _ = std::fs::remove_file(&parts);
        } else {
            let b: Vec<u8> = self.have.lock().unwrap().iter().map(|&h| h as u8).collect();
            let _ = std::fs::write(&parts, b);
        }
    }

    /// The first 1 MB piece still missing, from where the game read last (round to the start).
    fn next_chunk(&self) -> Option<u64> {
        let have = self.have.lock().unwrap();
        let per = (CHUNK / SUB) as usize;
        let chunks = have.len().div_ceil(per);
        let start = (self.last.load(Ordering::SeqCst) / CHUNK) as usize;
        (0..chunks).map(|i| (start + i) % chunks).find(|&c| have[c * per..((c + 1) * per).min(have.len())].iter().any(|h| !*h)).map(|c| c as u64)
    }

    /// Fetch bytes [from, to) from the server into the disc and mark the whole pieces in it.
    fn fetch(&self, from: u64, to: u64) -> Result<(), String> {
        self.fetch_within(from, to, Duration::from_secs(60))
    }

    fn fetch_within(&self, from: u64, to: u64, limit: Duration) -> Result<(), String> {
        let (url, token) = (self.url.clone(), self.token.clone());
        let bytes = tauri::async_runtime::block_on(async move {
            let r = crate::net::data_client()
                .get(&url)
                .bearer_auth(&token)
                .header(reqwest::header::RANGE, format!("bytes={}-{}", from, to - 1))
                .timeout(limit)
                .send()
                .await
                .map_err(|e| e.to_string())?;
            if r.status() != reqwest::StatusCode::PARTIAL_CONTENT && !(r.status().is_success() && from == 0) {
                return Err(format!("the server answered {}", r.status()));
            }
            r.bytes().await.map_err(|e| e.to_string())
        })?;
        let got = bytes.len() as u64;
        if got < to - from {
            return Err("short answer".into());
        }
        pwrite(&self.file, &bytes[..(to - from) as usize], from).map_err(|e| e.to_string())?;
        let mut have = self.have.lock().unwrap();
        let first = from.div_ceil(SUB);
        let last = if to == self.size { have.len() as u64 } else { to / SUB };
        for i in first..last {
            if !have[i as usize] {
                have[i as usize] = true;
                self.missing.fetch_sub(1, Ordering::SeqCst);
            }
        }
        drop(have);
        if self.missing.load(Ordering::SeqCst) == 0 {
            crate::config::log(&format!("stream: {} is all here", self.path.display()));
        }
        self.save(self.missing.load(Ordering::SeqCst) == 0);
        Ok(())
    }

    /// Read from the disc at `off`, fetching what isn't here yet first.
    pub fn read_at(&self, buf: &mut [u8], off: u64) -> std::io::Result<usize> {
        if off >= self.size {
            return Ok(0);
        }
        let len = (buf.len() as u64).min(self.size - off);
        self.touched.store(now_ms(), Ordering::SeqCst);
        self.note_read(off, len);
        // reading straight on: a bigger piece each time
        let straight = off == self.next.load(Ordering::SeqCst);
        let win = if straight { (self.win.load(Ordering::SeqCst) * 2).min(MAX_WIN) } else { MIN_WIN };
        self.win.store(win, Ordering::SeqCst);
        self.last.store(off, Ordering::SeqCst);
        self.next.store(off + len, Ordering::SeqCst);
        let (a, b) = (off / SUB, (off + len - 1) / SUB);
        loop {
            let miss = {
                let have = self.have.lock().unwrap();
                (a..=b).find(|&i| !have[i as usize])
            };
            let Some(m) = miss else { break };
            // from the first missing piece: `win` pieces, but not into ones already here
            let mut end = m + 1;
            {
                let have = self.have.lock().unwrap();
                let limit = (b + 1).max(m + win);
                while end < limit && (end as usize) < have.len() && !have[end as usize] {
                    end += 1;
                }
            }
            // the game waits on this one: small, so a stalled request is given up on soon
            note_wait();
            let mut tries = 0;
            let t = Instant::now();
            loop {
                match self.fetch_within(m * SUB, (end * SUB).min(self.size), Duration::from_secs(10)) {
                    Ok(()) => break,
                    Err(e) if tries < 8 => {
                        tries += 1;
                        crate::config::log(&format!("stream: retrying a read ({e})"));
                        std::thread::sleep(Duration::from_millis(250 * tries));
                    }
                    Err(e) => return Err(std::io::Error::other(e)),
                }
            }
            WAITED_MS.fetch_add(t.elapsed().as_millis() as u64, Ordering::Relaxed);
            note_wait();
            if t.elapsed() > Duration::from_secs(2) {
                crate::config::log(&format!("stream: a read waited {:.1} s for the server", t.elapsed().as_secs_f32()));
            }
        }
        if straight {
            self.fetch_ahead(off + len, win);
        }
        let mut done = 0usize;
        while (done as u64) < len {
            let n = pread(&self.file, &mut buf[done..len as usize], off + done as u64)?;
            if n == 0 {
                break;
            }
            done += n;
        }
        Ok(done)
    }

    /// A game reading straight on: the `win` pieces after `from` are fetched now, in the
    /// background, so its next read finds them here (one fetch at a time per file).
    fn fetch_ahead(self: &Self, from: u64, win: u64) {
        if from >= self.size || self.ahead.swap(true, Ordering::SeqCst) {
            return;
        }
        let first = from / SUB;
        let (m, end) = {
            let have = self.have.lock().unwrap();
            let n = have.len() as u64;
            let Some(m) = (first..(first + win).min(n)).find(|&i| !have[i as usize]) else {
                self.ahead.store(false, Ordering::SeqCst);
                return;
            };
            let mut end = m + 1;
            while end < (m + win).min(n) && !have[end as usize] {
                end += 1;
            }
            (m, end)
        };
        let Some(me) = STREAMS.lock().unwrap().iter().find(|s| std::ptr::eq(s.as_ref(), self)).cloned() else {
            self.ahead.store(false, Ordering::SeqCst);
            return;
        };
        std::thread::spawn(move || {
            let _ = me.fetch_within(m * SUB, (end * SUB).min(me.size), Duration::from_secs(20));
            me.ahead.store(false, Ordering::SeqCst);
        });
    }

    /// The game read [off, off+len): its 1 MB pieces go on the boot list while it's starting.
    fn note_read(&self, off: u64, len: u64) {
        if self.opened.elapsed() > Duration::from_secs(BOOT_SECS) {
            return;
        }
        let mut r = self.reads.lock().unwrap();
        for c in (off / CHUNK)..=((off + len.max(1) - 1) / CHUNK) {
            if r.0.len() >= BOOT_MAX {
                return;
            }
            if r.1.insert(c as u32) {
                r.0.push(c as u32);
            }
        }
    }

    /// The game ended: what it read while starting goes to the server, so the next start
    /// (anyone's) fetches it up front.
    fn report_boot_list(&self) {
        let chunks = self.reads.lock().unwrap().0.clone();
        let Some((base, gid, key)) = url_parts(&self.url) else { return };
        if chunks.len() < 2 {
            return;
        }
        let token = self.token.clone();
        std::thread::spawn(move || {
            let n = chunks.len();
            let r = tauri::async_runtime::block_on(async move {
                crate::net::data_client()
                    .post(format!("{base}/api/games/{gid}/readmap"))
                    .bearer_auth(&token)
                    .json(&serde_json::json!({ "file": key, "chunks": chunks }))
                    .timeout(Duration::from_secs(15))
                    .send()
                    .await
                    .map(|r| r.status())
            });
            crate::config::log(&format!("stream: boot list of game {gid} sent ({n} MB read while starting): {r:?}"));
        });
    }

    /// What the game read while starting last time (anyone's start, the server's boot list):
    /// fetched now, a few pieces at once, before the rest of the background download, so the
    /// game finds it here instead of waiting on the server for each piece as it asks.
    fn fetch_boot_list(self: Arc<Self>) {
        let Some((base, gid, key)) = url_parts(&self.url) else { return };
        let list = boot_lists(&base, gid, &self.token).remove(&key).unwrap_or_default();
        if list.is_empty() {
            return;
        }
        // runs of neighbouring pieces still missing, in the order the game read them, 4 MB at most
        let mut runs: std::collections::VecDeque<(u64, u64)> = Default::default();
        {
            let have = self.have.lock().unwrap();
            let per = (CHUNK / SUB) as usize;
            let missing = |c: u64| {
                let a = c as usize * per;
                a < have.len() && have[a..(a + per).min(have.len())].iter().any(|h| !*h)
            };
            for &c in &list {
                let c = c as u64;
                if !missing(c) {
                    continue;
                }
                match runs.back_mut() {
                    Some((a, b)) if *b == c && *b - *a < 4 => *b = c + 1,
                    _ => runs.push_back((c, c + 1)),
                }
            }
        }
        if runs.is_empty() {
            return;
        }
        let mb: u64 = runs.iter().map(|(a, b)| b - a).sum();
        let t = Instant::now();
        PLANNING.fetch_add(1, Ordering::SeqCst);
        let runs = Mutex::new(runs);
        // (two at a time: the line is shared with the game's own reads)
        std::thread::scope(|sc| {
            for _ in 0..2 {
                sc.spawn(|| loop {
                    if self.stop.load(Ordering::SeqCst) {
                        return;
                    }
                    let Some((a, b)) = runs.lock().unwrap().pop_front() else { return };
                    let (from, to) = (a * CHUNK, (b * CHUNK).min(self.size));
                    let here = {
                        let have = self.have.lock().unwrap();
                        (from / SUB..to.div_ceil(SUB)).all(|i| have.get(i as usize).copied().unwrap_or(true))
                    };
                    if !here {
                        let _ = self.fetch_within(from, to, Duration::from_secs(30));
                    }
                });
            }
        });
        PLANNING.fetch_sub(1, Ordering::SeqCst);
        crate::config::log(&format!("stream: {}: the {mb} MB it read while starting last time fetched in {:.1} s",
            self.path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default(), t.elapsed().as_secs_f32()));
    }

    /// When the game last read this file (0: not yet).
    pub fn touched_ms(&self) -> u64 {
        self.touched.load(Ordering::SeqCst)
    }

    /// The background's next step for this file: fetch the next missing 8 MB; false once it's all here.
    pub fn fill_step(&self) -> Result<bool, String> {
        if self.missing.load(Ordering::SeqCst) == 0 {
            return Ok(false);
        }
        while (game_waiting() || PLANNING.load(Ordering::SeqCst) > 0) && !self.stop.load(Ordering::SeqCst) {
            std::thread::sleep(Duration::from_millis(100));
        }
        let Some(c) = self.next_chunk() else { return Ok(false) };
        let from = c * CHUNK;
        self.fetch(from, (from + CHUNK * 8).min(self.size))?;
        Ok(self.missing.load(Ordering::SeqCst) > 0)
    }

    pub fn is_complete(&self) -> bool {
        self.missing.load(Ordering::SeqCst) == 0
    }

    /// Fetch everything still missing now (a core that wants the whole disc in memory).
    pub fn fill_all(&self) -> Result<(), String> {
        while self.missing.load(Ordering::SeqCst) > 0 {
            let Some(c) = self.next_chunk() else { break };
            let from = c * CHUNK;
            self.fetch(from, (from + CHUNK * 8).min(self.size))?;
        }
        Ok(())
    }
}

pub fn pread(f: &File, buf: &mut [u8], off: u64) -> std::io::Result<usize> {
    #[cfg(unix)]
    {
        use std::os::unix::fs::FileExt;
        f.read_at(buf, off)
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::FileExt;
        f.seek_read(buf, off)
    }
}

pub fn pwrite(f: &File, mut buf: &[u8], mut off: u64) -> std::io::Result<()> {
    while !buf.is_empty() {
        #[cfg(unix)]
        let n = {
            use std::os::unix::fs::FileExt;
            f.write_at(buf, off)?
        };
        #[cfg(windows)]
        let n = {
            use std::os::windows::fs::FileExt;
            f.seek_write(buf, off)?
        };
        if n == 0 {
            return Err(std::io::Error::other("couldn't write"));
        }
        buf = &buf[n..];
        off += n as u64;
    }
    Ok(())
}
