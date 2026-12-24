//! Step mode: netplay's frame-by-frame control of the core, for the page's netcode
//! (frontend/src/player/sync.js), as the browser's patched RetroArch does it
//! (cores/apply_patch.py, "RcadeStation step mode"). The core runs only the frames the
//! page grants, each with the inputs the page wrote for it into the input ring; before
//! each frame its state is kept in a ring of snapshots, so the page can roll back to
//! any of the last 16 frames and run them again with corrected inputs.
//!
//! Everything here follows that C exactly (the clearing before a save, the load-and-save
//! again at frames 60k+1, the save RAM kept beside each snapshot, the silent re-runs),
//! because machines that play together must stay identical, the browser's included.
//!
//! Lockstep (["lockstep", 1]): the big 3D systems (Dreamcast, GameCube, Wii, PS2), whose
//! states are 38-176 MB, too big to keep one before every frame. sync.js then never runs a
//! frame before everyone's inputs for it are in, so nothing is ever rolled back: no snapshots
//! at all, a fingerprint of the system RAM before frames 60k+1 (a few ms, against 20+ for a
//! state), and a state saved there and then when the page asks for the frame about to run
//! (a resync, a spectator). Checked 2026-12-23 with a headless host (save, load in a fresh
//! process, 3600-5400 frames of random inputs, RAM equal every 60 frames): exact with
//! Flycast's threaded rendering off, Dolphin's dual core off (sync.js SYNC_OPTIONS), and a
//! PCSX2 that ran 6+ frames of its own boot before the load (sync.js runs 60 first).
//!
//! The page talks to it in batches (see `batch`): the ops it made since the last one,
//! in order, with the whole input ring; the granted frames run at the end of the batch,
//! as the browser's core runs them right after the page's tick.

use super::*;

pub const Q: usize = 64; // frames in the input ring
pub const USERS: usize = 4;
pub const KEYS: usize = 24;
const SNAPS: usize = 16;
pub const RING_BYTES: usize = Q * USERS * KEYS * 2;
/// sync.js hashes states this big a 32-bit word at a time (its BIG_STATE)
const BIG_STATE: usize = 6 << 20;

/// The save-state context the core is told (RETRO_ENVIRONMENT_GET_SAVESTATE_CONTEXT):
/// rollback netplay while step mode saves or loads, as the browser's RetroArch says.
pub static NETPLAY_CONTEXT: AtomicBool = AtomicBool::new(false);
/// a frame run again after a rollback: its sound was already heard
pub static MUTE: AtomicBool = AtomicBool::new(false);
/// While step mode is on: what the controllers read (the inputs of the frame running),
/// in the browser's 24 keys per player (16 buttons, then each stick direction).
pub static APPLIED: Mutex<Option<[[i16; KEYS]; USERS]>> = Mutex::new(None);

/// For cores that read the frame's inputs themselves (the CPC's keyboard: cores/patches/cap32.py
/// part 2, through retro_rcade_step_hooks): the input ring and the frame running, as the
/// browser's rcade_input_ptr() and rcade_frame() give them.
static HOOK_RING: std::sync::atomic::AtomicPtr<i16> = std::sync::atomic::AtomicPtr::new(std::ptr::null_mut());
static HOOK_FRAME: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
static ZERO_RING: [i16; Q * USERS * KEYS] = [0; Q * USERS * KEYS];

pub unsafe extern "C" fn hook_input_ptr() -> *mut c_void {
    let p = HOOK_RING.load(Ordering::SeqCst);
    if p.is_null() { ZERO_RING.as_ptr() as *mut c_void } else { p as *mut c_void }
}

pub unsafe extern "C" fn hook_frame() -> c_uint {
    HOOK_FRAME.load(Ordering::SeqCst)
}

#[derive(Default)]
pub struct Step {
    on: bool,
    granted: i32,
    next: u32,
    heard: u32,
    inputs: Vec<i16>, // Q * USERS * KEYS
    snap_buf: Vec<u8>,
    snap_size: usize,
    snap_frame: [u32; SNAPS],
    snap_ok: [bool; SNAPS],
    sram_buf: Vec<u8>,
    sram_size: usize,
    reload: bool,
    /// fingerprints of the snapshots before frames 60k+1 (sync.js's fingerprint), by frame
    hashes: std::collections::BTreeMap<u32, u32>,
    /// no snapshots, no rollback: see the top of this file
    lockstep: bool,
}

/// The core's state calls with the netplay context on, as the browser's rcade_* do.
fn ctx<T>(f: impl FnOnce() -> T) -> T {
    NETPLAY_CONTEXT.store(true, Ordering::SeqCst);
    let r = f();
    NETPLAY_CONTEXT.store(false, Ordering::SeqCst);
    r
}

fn fnv(bytes: &[u8]) -> u32 {
    let mut h: u32 = 2166136261;
    for b in bytes {
        h = (h ^ *b as u32).wrapping_mul(16777619);
    }
    h
}

/// sync.js's stateHash: big states a word at a time (when the state's place in the core's
/// memory is 4-aligned; the browser's ring starts aligned, so that's the slot's offset)
fn state_hash(bytes: &[u8], offset: usize) -> u32 {
    let n = bytes.len();
    if n < BIG_STATE || offset & 3 != 0 {
        return fnv(bytes);
    }
    let mut h: u32 = 2166136261;
    for w in bytes.chunks_exact(4) {
        h = (h ^ u32::from_le_bytes([w[0], w[1], w[2], w[3]])).wrapping_mul(16777619);
    }
    for b in &bytes[n & !3..] {
        h = (h ^ *b as u32).wrapping_mul(16777619);
    }
    h
}

impl Step {
    pub fn new() -> Self {
        HOOK_RING.store(std::ptr::null_mut(), Ordering::SeqCst);   // (the last game's ring is gone)
        Step { inputs: vec![0; Q * USERS * KEYS], ..Default::default() }
    }

    pub fn on(&self) -> bool {
        self.on
    }

    fn state_size(core: &Core) -> usize {
        ctx(|| unsafe { (core.serialize_size)() })
    }

    fn region(core: &Core, id: c_uint) -> Option<&'static mut [u8]> {
        unsafe {
            let p = (core.get_memory_data)(id) as *mut u8;
            let n = if p.is_null() { 0 } else { (core.get_memory_size)(id) };
            (n > 0).then(|| std::slice::from_raw_parts_mut(p, n))
        }
    }

    fn sram(core: &Core) -> Option<&'static mut [u8]> {
        unsafe {
            let p = (core.get_memory_data)(MEMORY_SAVE_RAM) as *mut u8;
            let n = if p.is_null() { 0 } else { (core.get_memory_size)(MEMORY_SAVE_RAM) };
            (n > 0).then(|| std::slice::from_raw_parts_mut(p, n))
        }
    }

    pub fn set_mode(&mut self, on: bool) {
        self.on = on;
        self.granted = 0;
        self.snap_ok = [false; SNAPS];
        self.hashes.clear();
        *APPLIED.lock().unwrap() = if on { Some([[0; KEYS]; USERS]) } else { None };
    }

    fn set_frame(&mut self, f: u32) {
        self.next = f;
        self.heard = f;
        self.granted = 0;
        self.snap_ok = [false; SNAPS];
        self.hashes.clear();
    }

    fn apply_inputs(&self, frame: u32) {
        let base = (frame as usize % Q) * USERS * KEYS;
        let mut a = [[0i16; KEYS]; USERS];
        for (u, row) in a.iter_mut().enumerate() {
            row.copy_from_slice(&self.inputs[base + u * KEYS..base + (u + 1) * KEYS]);
        }
        *APPLIED.lock().unwrap() = Some(a);
    }

    fn snapshot(&mut self, core: &Core, frame: u32) {
        let slot = frame as usize % SNAPS;
        let need = Self::state_size(core);
        if need > self.snap_size {
            // (re)allocate the whole ring
            self.snap_buf = vec![0; need * SNAPS];
            self.snap_size = need;
            self.snap_ok = [false; SNAPS];
        }
        let size = self.snap_size;
        let range = slot * size..(slot + 1) * size;
        let reload = self.reload;
        let ok = ctx(|| unsafe {
            let buf = &mut self.snap_buf[range.clone()];
            buf.fill(0);
            let mut ok = (core.serialize)(buf.as_mut_ptr() as *mut c_void, size);
            // the snapshots the page fingerprints are kept in "loaded" form (see the C);
            // with reload, every snapshot is loaded back (twice)
            if ok
                && (reload || frame % 60 == 1)
                && (core.unserialize)(buf.as_ptr() as *const c_void, size)
                && (!reload || (core.unserialize)(buf.as_ptr() as *const c_void, size))
                && frame % 60 == 1
            {
                buf.fill(0);
                ok = (core.serialize)(buf.as_mut_ptr() as *mut c_void, size);
            }
            ok
        });
        self.snap_ok[slot] = ok;
        self.snap_frame[slot] = frame;
        if frame % 60 == 1 {
            if ok {
                let n = Self::state_size(core).min(size);
                self.hashes.insert(frame, state_hash(&self.snap_buf[range.start..range.start + n], range.start));
            } else {
                self.hashes.remove(&frame);
            }
            while self.hashes.len() > 40 {
                let first = *self.hashes.keys().next().unwrap();
                self.hashes.remove(&first);
            }
        }
        let sram = Self::sram(core);
        let sn = sram.as_ref().map(|s| s.len()).unwrap_or(0);
        if sn != self.sram_size {
            self.sram_buf = vec![0; sn * SNAPS];
            self.sram_size = sn;
        }
        if let Some(s) = sram {
            self.sram_buf[slot * sn..(slot + 1) * sn].copy_from_slice(s);
        }
    }

    /// Lockstep's fingerprint before frame `frame` (60k+1): the system RAM, a word at a time
    /// (sync.js's big-state hash); a core that shows no system RAM hashes its whole state.
    fn fingerprint(&mut self, core: &Core, frame: u32) {
        let h = match Self::region(core, MEMORY_SYSTEM_RAM) {
            Some(ram) => {
                // (debugging a drift: RCADE_FP_DUMP=dir keeps each fingerprinted RAM)
                if let Ok(dir) = std::env::var("RCADE_FP_DUMP") {
                    let _ = std::fs::write(format!("{dir}/{}-{frame}.ram", std::process::id()), &ram[..]);
                    let want = std::env::var("RCADE_FP_STATE").unwrap_or_default();
                    if want.split(',').any(|w| w == frame.to_string()) {
                        let size = Self::state_size(core);
                        let mut buf = vec![0u8; size];
                        if ctx(|| unsafe { (core.serialize)(buf.as_mut_ptr() as *mut c_void, size) }) {
                            let _ = std::fs::write(format!("{dir}/{}-{frame}.state", std::process::id()), &buf);
                        }
                    }
                }
                Some(state_hash(ram, 0))
            }
            None => {
                let size = Self::state_size(core);
                let mut buf = vec![0u8; size];
                (size > 0 && ctx(|| unsafe { (core.serialize)(buf.as_mut_ptr() as *mut c_void, size) }))
                    .then(|| {
                        // (debugging a drift: RCADE_FP_DUMP=dir keeps each fingerprinted state)
                        if let Ok(dir) = std::env::var("RCADE_FP_DUMP") {
                            let _ = std::fs::write(format!("{dir}/{}-{frame}.state", std::process::id()), &buf);
                        }
                        state_hash(&buf, 0)
                    })
            }
        };
        match h {
            Some(h) => { self.hashes.insert(frame, h); }
            None => { self.hashes.remove(&frame); }
        }
        while self.hashes.len() > 40 {
            let first = *self.hashes.keys().next().unwrap();
            self.hashes.remove(&first);
        }
    }

    /// The state now, saved and loaded back (sync.js sendState "start"): every machine
    /// carries on from the loaded form, as some cores rewrite a few fields when one loads.
    fn save_now(core: &Core) -> Option<Vec<u8>> {
        let size = Self::state_size(core);
        let mut buf = vec![0u8; size];
        let ok = size > 0
            && ctx(|| unsafe {
                let ok = (core.serialize)(buf.as_mut_ptr() as *mut c_void, size);
                ok && { (core.unserialize)(buf.as_ptr() as *const c_void, size); true }
            });
        ok.then_some(buf)
    }

    /// Run every granted frame now (more than one only after a rollback).
    pub fn run_granted(&mut self, core: &Core, sh: &Shared) {
        let mut budget = 32;
        while self.granted > 0 && budget > 0 {
            budget -= 1;
            let next = self.next;
            if !self.lockstep {
                self.snapshot(core, next); // state *before* frame next
            } else if next % 60 == 1 {
                self.fingerprint(core, next);
            }
            self.apply_inputs(next);
            debug_trace(core, next);
            HOOK_RING.store(self.inputs.as_mut_ptr(), Ordering::SeqCst);
            HOOK_FRAME.store(next, Ordering::SeqCst);
            MUTE.store(next < self.heard, Ordering::Relaxed);
            {
                let _st = stage::at(stage::RUN, 0);
                unsafe { call_core(*core.run) };
            }
            hw::pump();
            sh.frames.fetch_add(1, Ordering::Relaxed);
            if next >= self.heard {
                self.heard = next + 1;
            }
            self.next += 1;
            self.granted -= 1;
        }
        MUTE.store(false, Ordering::Relaxed);
    }

    fn rollback(&mut self, core: &Core, f: u32) -> bool {
        let slot = f as usize % SNAPS;
        if !self.snap_ok[slot] || self.snap_frame[slot] != f {
            return false;
        }
        let size = self.snap_size;
        let buf = &self.snap_buf[slot * size..(slot + 1) * size];
        let reload = self.reload;
        let ok = ctx(|| unsafe {
            if !(core.unserialize)(buf.as_ptr() as *const c_void, size) {
                return false;
            }
            if reload {
                (core.unserialize)(buf.as_ptr() as *const c_void, size); // (twice, as in snapshot)
            }
            true
        });
        if !ok {
            return false;
        }
        if self.sram_size > 0 {
            if let Some(s) = Self::sram(core).filter(|s| s.len() == self.sram_size) {
                s.copy_from_slice(&self.sram_buf[slot * self.sram_size..(slot + 1) * self.sram_size]);
            }
        }
        self.next = f;
        self.granted = 0;
        true
    }

    fn snapshot_bytes(&self, core: &Core, f: u32) -> Option<Vec<u8>> {
        let slot = f as usize % SNAPS;
        (self.snap_ok[slot] && self.snap_frame[slot] == f).then(|| {
            let n = Self::state_size(core).min(self.snap_size);
            self.snap_buf[slot * self.snap_size..slot * self.snap_size + n].to_vec()
        })
    }

    /// One batch from the page. `ops` (JSON array of arrays) in order:
    ///   ["mode", 0|1]   step mode on or off
    ///   ["grant", n]    n more frames to run
    ///   ["frame", f]    the frame count is now f (rcade_set_frame)
    ///   ["rollback", f] back to the state before frame f
    ///   ["reload", 0|1] rcade_set_reload
    ///   ["load", off, state_len, sram_len]  the host's save RAM (if its size matches) then
    ///                   its state, from `body` (after the ring)
    ///   ["save"]        the state now, saved and loaded back (sync.js sendState "start")
    ///   ["snap", f]     the snapshot from before frame f
    ///   ["sram"]        the save RAM now
    ///   ["msizes", id..] the sizes of the core's memory regions ({"sizes": [..]})
    ///   ["mem", id]     a memory region's bytes; ["memset", id, off, body_off, len] writes into one
    ///   ["reset"]       the machine's reset button (in order with the rest)
    /// `ring` is the page's input ring (Q x USERS x KEYS int16, little-endian).
    /// The reply: JSON (frame, state size, the snapshots there are, fingerprints, and per
    /// op its result, blobs as [offset, length] into the bytes after the JSON), as
    /// [u32 json length][json][blobs].
    pub fn batch(&mut self, core: &Core, sh: &Shared, ops: &[serde_json::Value], ring: &[u8], body: &[u8]) -> Vec<u8> {
        if ring.len() == RING_BYTES {
            for (i, v) in ring.chunks_exact(2).enumerate() {
                self.inputs[i] = i16::from_le_bytes([v[0], v[1]]);
            }
        }
        let mut results = vec![];
        let mut blobs: Vec<u8> = vec![];
        let mut blob = |b: Option<Vec<u8>>, blobs: &mut Vec<u8>| -> serde_json::Value {
            match b {
                Some(b) => {
                    let at = blobs.len();
                    blobs.extend_from_slice(&b);
                    serde_json::json!([at, b.len()])
                }
                None => serde_json::Value::Null,
            }
        };
        for op in ops {
            let name = op.get(0).and_then(|v| v.as_str()).unwrap_or("");
            let n = |i: usize| op.get(i).and_then(|v| v.as_i64()).unwrap_or(0);
            let r = match name {
                "mode" => {
                    self.set_mode(n(1) != 0);
                    serde_json::Value::Null
                }
                "grant" => {
                    self.granted += n(1) as i32;
                    serde_json::Value::Null
                }
                "frame" => {
                    self.set_frame(n(1) as u32);
                    serde_json::Value::Null
                }
                "rollback" => serde_json::json!(self.rollback(core, n(1) as u32)),
                "reload" => {
                    self.reload = n(1) != 0;
                    serde_json::Value::Null
                }
                "lockstep" => {
                    self.lockstep = n(1) != 0;
                    self.snap_ok = [false; SNAPS];
                    self.snap_buf = vec![]; // (a rollback ring of 160 MB states, given back)
                    self.snap_size = 0;
                    self.hashes.clear();
                    serde_json::Value::Null
                }
                "load" => {
                    let (off, sl, rl) = (n(1) as usize, n(2) as usize, n(3) as usize);
                    let ok = body.len() >= off + sl + rl && {
                        if rl > 0 {
                            if let Some(s) = Self::sram(core).filter(|s| s.len() == rl) {
                                s.copy_from_slice(&body[off + sl..off + sl + rl]);
                            }
                        }
                        let st = &body[off..off + sl];
                        debug_state("load", self.next, st);
                        ctx(|| unsafe { (core.unserialize)(st.as_ptr() as *const c_void, st.len()) })
                    };
                    serde_json::json!(ok)
                }
                "save" => blob(Self::save_now(core), &mut blobs),
                // (lockstep keeps no snapshots: the frame about to run is saved now, and an older
                // one is refused, so the page asks again with the frame count it then has)
                "snap" if self.lockstep => blob((n(1) as u32 == self.next).then(|| Self::save_now(core)).flatten()
                    .inspect(|b| debug_state("snap", self.next, b)), &mut blobs),
                "snap" => blob(self.snapshot_bytes(core, n(1) as u32), &mut blobs),
                "sram" => blob(Self::sram(core).map(|s| s.to_vec()), &mut blobs),
                // the core's memory regions by id (the link cable's: cores/patches/gambatte.py ...)
                // (in an object: a bare array of two numbers or more reads as a blob's place)
                "msizes" => serde_json::json!({ "sizes": op.as_array().map(|a| a[1..].iter()
                    .map(|v| unsafe { (core.get_memory_size)(v.as_u64().unwrap_or(0) as c_uint) })
                    .collect::<Vec<_>>()).unwrap_or_default() }),
                "mem" => blob(Self::region(core, n(1) as c_uint).map(|m| m.to_vec()), &mut blobs),
                "memset" => {
                    // [id, offset in the region, offset in body (after the ring), length]
                    let (off, at, len) = (n(2) as usize, n(3) as usize, n(4) as usize);
                    let ok = match Self::region(core, n(1) as c_uint) {
                        Some(m) if off + len <= m.len() && at + len <= body.len() => {
                            m[off..off + len].copy_from_slice(&body[at..at + len]);
                            true
                        }
                        _ => false,
                    };
                    serde_json::json!(ok)
                }
                "reset" => {
                    unsafe { (core.reset)() };
                    serde_json::Value::Null
                }
                _ => serde_json::Value::Null,
            };
            results.push(r);
        }
        if self.on {
            self.run_granted(core, sh);
        }
        let snaps: Vec<u32> = (0..SNAPS).filter(|&i| self.snap_ok[i]).map(|i| self.snap_frame[i]).collect();
        let hashes: Vec<[u32; 2]> = self.hashes.iter().map(|(f, h)| [*f, *h]).collect();
        let json = serde_json::json!({
            "next": self.next, "size": Self::state_size(core), "snaps": snaps, "hashes": hashes, "results": results,
        })
        .to_string();
        let mut out = Vec::with_capacity(4 + json.len() + blobs.len());
        out.extend_from_slice(&(json.len() as u32).to_le_bytes());
        out.extend_from_slice(json.as_bytes());
        out.extend_from_slice(&blobs);
        out
    }
}

/// (debugging a drift: RCADE_FP_DUMP=dir also logs each frame's inputs and the RAM before it)
fn quick_hash(r: &[u8]) -> u32 {
    let mut h: u64 = 0xcbf29ce484222325;
    for c in r.chunks_exact(8) {
        h = (h ^ u64::from_le_bytes(c.try_into().unwrap())).wrapping_mul(0x100000001b3).rotate_left(5);
    }
    (h ^ (h >> 32)) as u32
}

/// (debugging a drift: with RCADE_FP_DUMP, the states a lockstep repair sent and loaded)
fn debug_state(tag: &str, frame: u32, st: &[u8]) {
    if let Ok(dir) = std::env::var("RCADE_FP_STATES") {
        let _ = std::fs::write(format!("{dir}/{}-{tag}-{frame}.state", std::process::id()), st);
    }
}

fn debug_trace(core: &Core, frame: u32) {
    use std::io::Write;
    static LOG: std::sync::OnceLock<Option<Mutex<std::fs::File>>> = std::sync::OnceLock::new();
    let log = LOG.get_or_init(|| {
        let dir = std::env::var("RCADE_FP_DUMP").ok()?;
        if std::env::var("RCADE_FP_NOTRACE").is_ok() { return None; }
        std::fs::File::create(format!("{dir}/{}.trace", std::process::id())).ok().map(Mutex::new)
    });
    if log.is_none() && std::env::var("RCADE_FP_DELTA").is_err() { return; }
    let lite = std::env::var("RCADE_FP_LITE").is_ok();
    let region = log.as_ref().and_then(|_| Step::region(core, MEMORY_SYSTEM_RAM));
    let ram = region.as_ref().map(|r| if lite { quick_hash(r) } else { state_hash(r, 0) }).unwrap_or(0);
    let region = if lite { None } else { region };
    let blocks = region.map(|r| r.chunks(1 << 16).map(|c| format!("{:08x}", fnv(c))).collect::<Vec<_>>().join(",")).unwrap_or_default();
    let ins = APPLIED.lock().unwrap().map(|a| {
        a.iter().take(2).map(|k| k.iter().map(|v| v.to_string()).collect::<Vec<_>>().join(",")).collect::<Vec<_>>().join(" | ")
    }).unwrap_or_default();
    // (RCADE_FP_DELTA=from-to: every 64 KB block of RAM that changed, each frame, in <pid>.delta)
    if let (Ok(r), Ok(dir)) = (std::env::var("RCADE_FP_DELTA"), std::env::var("RCADE_FP_DUMP")) {
        static PREV: Mutex<Vec<u32>> = Mutex::new(Vec::new());
        static OUT: std::sync::OnceLock<Mutex<std::fs::File>> = std::sync::OnceLock::new();
        let (from, to) = r.split_once('-').map(|(a, b)| (a.parse().unwrap_or(0u32), b.parse().unwrap_or(0u32))).unwrap_or((0, 0));
        if frame >= from && frame <= to {
            if let Some(ram) = Step::region(core, MEMORY_SYSTEM_RAM) {
                let out = OUT.get_or_init(|| Mutex::new(std::fs::File::create(format!("{dir}/{}.delta", std::process::id())).unwrap()));
                let mut prev = PREV.lock().unwrap();
                let mut o = out.lock().unwrap();
                for (i, c) in ram.chunks(1 << 16).enumerate() {
                    let h = fnv(c);
                    if prev.len() <= i { prev.push(!h); }
                    if prev[i] != h || frame == from {
                        prev[i] = h;
                        let _ = o.write_all(&frame.to_le_bytes());
                        let _ = o.write_all(&(i as u32).to_le_bytes());
                        let _ = o.write_all(c);
                    }
                }
            }
        }
    }
    // (RCADE_FP_PRESS=n: the RAM of the n frames after the first button press, each frame)
    {
        use std::sync::atomic::AtomicU32;
        static LEFT: AtomicU32 = AtomicU32::new(u32::MAX);
        let pressed = APPLIED.lock().unwrap().map(|a| a.iter().any(|k| k[3] != 0)).unwrap_or(false);
        let l = LEFT.load(Ordering::Relaxed);
        if (l == u32::MAX || l == 0) && pressed && frame > 600 {
            LEFT.store(std::env::var("RCADE_FP_PRESS").ok().and_then(|v| v.parse().ok()).unwrap_or(0), Ordering::Relaxed);
        }
        let left = LEFT.load(Ordering::Relaxed);
        if left != u32::MAX && left > 0 {
            LEFT.store(left - 1, Ordering::Relaxed);
            if let (Ok(dir), Some(r)) = (std::env::var("RCADE_FP_DUMP"), Step::region(core, MEMORY_SYSTEM_RAM)) {
                let _ = std::fs::write(format!("{dir}/{}-{frame}.ram", std::process::id()), &r[..]);
            }
        }
    }
    #[allow(deprecated)]
    let csr = unsafe { std::arch::x86_64::_mm_getcsr() };
    if let Some(log) = log { let _ = writeln!(log.lock().unwrap(), "{frame} {ram:08x} {ins} # {blocks} # csr {csr:08x} thread {:?}", std::thread::current().id()); }
}

/// What a controller reads while step mode is on: the frame's inputs, the way the
/// browser's EmulatorJS input driver turns its 24 keys into RetroPad values.
pub fn input(port: usize, device: c_uint, index: c_uint, id: c_uint) -> Option<i16> {
    let g = APPLIED.lock().unwrap();
    let a = g.as_ref()?;
    let k = &a[port];
    Some(match device & 0xff {
        DEVICE_JOYPAD if id == DEVICE_ID_JOYPAD_MASK => {
            let mut m = 0u16;
            for (i, v) in k.iter().take(16).enumerate() {
                if *v != 0 {
                    m |= 1 << i;
                }
            }
            m as i16
        }
        DEVICE_JOYPAD if id < 16 => (k[id as usize] != 0) as i16,
        // a stick: its + direction's value less its - direction's (right/down are +)
        DEVICE_ANALOG if index <= 1 && id <= 1 => {
            let plus = 16 + (index as usize) * 4 + (id as usize) * 2;
            (k[plus] as i32 - k[plus + 1] as i32).clamp(-32768, 32767) as i16
        }
        _ => 0,
    })
}
