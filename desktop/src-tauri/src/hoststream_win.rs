//! hoststream.rs on Windows: the emulator's window grabbed with ffmpeg's ddagrab (Desktop
//! Duplication: what the screen shows, so the window has to be on screen, as it is while the
//! host plays), its sound recorded with WASAPI (the emulator's own on Windows 11; the whole PC's
//! on Windows 10, which can't record one program), and ffmpeg fetched the first time.

use super::*;
use std::io::Write;
use std::sync::atomic::{AtomicBool, Ordering};
use windows::core::BOOL;
use windows::Win32::Foundation::{CloseHandle, HWND, LPARAM, POINT, RECT, STILL_ACTIVE};
use windows::Win32::Graphics::Dxgi::{CreateDXGIFactory1, IDXGIFactory1};
use windows::Win32::Graphics::Gdi::ClientToScreen;
use windows::Win32::System::Diagnostics::ToolHelp::{CreateToolhelp32Snapshot, Process32FirstW, Process32NextW, PROCESSENTRY32W, TH32CS_SNAPPROCESS};
use windows::Win32::System::Threading::{GetExitCodeProcess, OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION};
use windows::Win32::UI::WindowsAndMessaging::{EnumWindows, GetClientRect, GetWindowThreadProcessId, IsIconic, IsWindowVisible};

/// (a fixed build, so every host streams with the same ffmpeg)
const FFMPEG_URL: &str = "https://github.com/GyanD/codexffmpeg/releases/download/8.0.1/ffmpeg-8.0.1-essentials_build.zip";

pub fn ffmpeg_exe() -> std::path::PathBuf {
    crate::config::data_dir().join("tools").join("ffmpeg-8.0.1").join("ffmpeg.exe")
}

/// Downloads ffmpeg (about 100 MB, once) and keeps its ffmpeg.exe.
pub async fn fetch_ffmpeg() -> Result<(), String> {
    let exe = ffmpeg_exe();
    let dir = exe.parent().unwrap().to_path_buf();
    let zip = dir.with_extension("zip");
    let http = reqwest::Client::new();
    log("hoststream: downloading ffmpeg");
    crate::net::download(&http, FFMPEG_URL, None, &zip, &crate::net::Progress::default(), 0, 0)
        .await
        .map_err(|e| format!("couldn't download ffmpeg ({e})"))?;
    let out = exe.clone();
    tokio::task::spawn_blocking(move || -> Result<(), String> {
        let f = std::fs::File::open(&zip).map_err(|e| e.to_string())?;
        let mut z = zip::ZipArchive::new(f).map_err(|e| format!("ffmpeg's download isn't readable ({e})"))?;
        let name = (0..z.len())
            .filter_map(|i| z.by_index(i).ok().map(|e| e.name().to_string()))
            .find(|n| n.to_ascii_lowercase().ends_with("bin/ffmpeg.exe"))
            .ok_or("ffmpeg.exe isn't in the download")?;
        std::fs::create_dir_all(out.parent().unwrap()).map_err(|e| e.to_string())?;
        let mut src = z.by_name(&name).map_err(|e| e.to_string())?;
        let part = out.with_extension("exe.part");
        let mut dst = std::fs::File::create(&part).map_err(|e| e.to_string())?;
        std::io::copy(&mut src, &mut dst).map_err(|e| e.to_string())?;
        drop(dst);
        std::fs::rename(&part, &out).map_err(|e| e.to_string())?;
        let _ = std::fs::remove_file(&zip);
        Ok(())
    })
    .await
    .map_err(|e| e.to_string())?
}

pub fn alive(pid: u32) -> bool {
    unsafe {
        let Ok(h) = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) else { return false };
        let mut code = 0u32;
        let ok = GetExitCodeProcess(h, &mut code).is_ok();
        let _ = CloseHandle(h);
        ok && code == STILL_ACTIVE.0 as u32
    }
}

/// The emulator and the programs it started.
pub fn family(pid: u32) -> Vec<u32> {
    let mut parents: Vec<(u32, u32)> = vec![];
    unsafe {
        if let Ok(snap) = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0) {
            let mut e = PROCESSENTRY32W { dwSize: std::mem::size_of::<PROCESSENTRY32W>() as u32, ..Default::default() };
            if Process32FirstW(snap, &mut e).is_ok() {
                loop {
                    parents.push((e.th32ProcessID, e.th32ParentProcessID));
                    if Process32NextW(snap, &mut e).is_err() {
                        break;
                    }
                }
            }
            let _ = CloseHandle(snap);
        }
    }
    let mut out = vec![pid];
    let mut i = 0;
    while i < out.len() {
        let me = out[i];
        for &(p, pp) in &parents {
            if pp == me && p != 0 && !out.contains(&p) {
                out.push(p);
            }
        }
        i += 1;
    }
    out
}

/// The emulator's biggest visible window: its picture's place on the screen.
pub fn find_window(pids: &[u32]) -> Option<Win> {
    struct Found<'a> {
        pids: &'a [u32],
        best: Option<(HWND, u32, u32)>,
    }
    unsafe extern "system" fn each(h: HWND, l: LPARAM) -> BOOL {
        let f = &mut *(l.0 as *mut Found);
        let mut pid = 0u32;
        GetWindowThreadProcessId(h, Some(&mut pid));
        if f.pids.contains(&pid) && IsWindowVisible(h).as_bool() && !IsIconic(h).as_bool() {
            let mut r = RECT::default();
            if GetClientRect(h, &mut r).is_ok() {
                let (w, hh) = ((r.right - r.left).max(0) as u32, (r.bottom - r.top).max(0) as u32);
                if w >= 160 && hh >= 120 && f.best.is_none_or(|b| w * hh > b.1 * b.2) {
                    f.best = Some((h, w, hh));
                }
            }
        }
        true.into()
    }
    let mut f = Found { pids, best: None };
    unsafe {
        let _ = EnumWindows(Some(each), LPARAM(&mut f as *mut Found as isize));
    }
    let (h, w, hh) = f.best?;
    let mut p = POINT::default();
    unsafe {
        let _ = ClientToScreen(h, &mut p);
    }
    // which of the main graphics card's screens holds it, and where on that screen
    let (mut out, mut x, mut y) = (0u32, p.x, p.y);
    unsafe {
        if let Ok(fac) = CreateDXGIFactory1::<IDXGIFactory1>() {
            if let Ok(ad) = fac.EnumAdapters1(0) {
                let mut i = 0;
                while let Ok(o) = ad.EnumOutputs(i) {
                    if let Ok(d) = o.GetDesc() {
                        let r = d.DesktopCoordinates;
                        let (cx, cy) = (p.x + w as i32 / 2, p.y + hh as i32 / 2);
                        if cx >= r.left && cx < r.right && cy >= r.top && cy < r.bottom {
                            out = i;
                            x = p.x - r.left;
                            y = p.y - r.top;
                            break;
                        }
                    }
                    i += 1;
                }
            }
        }
    }
    Some(Win { id: h.0 as u64, w, h: hh, x: x.max(0), y: y.max(0), out })
}

/// ffmpeg grabbing the window's part of the screen and sending video RTP to `port`.
pub fn spawn_video(enc: Enc, win: &Win, port: u16) -> Result<Child, String> {
    let (w, h) = (win.w & !1, win.h & !1);
    let (ow, oh) = if h > 720 { (((w * 720 / h) + 1) & !1, 720) } else { (w, h) };
    let mut a: Vec<String> = ["-hide_banner", "-loglevel", "error", "-nostdin", "-fflags", "nobuffer", "-f", "lavfi", "-i"].map(String::from).to_vec();
    a.push(format!("ddagrab=output_idx={}:framerate=60:draw_mouse=0:offset_x={}:offset_y={}:video_size={w}x{h}", win.out, win.x, win.y));
    a.extend(enc.args(ow, oh, true));
    a.extend(["-bsf:v", "dump_extra=freq=keyframe", "-payload_type", "96", "-ssrc"].map(String::from));
    a.push(VIDEO_SSRC.to_string());
    a.extend(["-f", "rtp", "-pkt_size", "1200"].map(String::from));
    a.push(format!("rtp://127.0.0.1:{port}"));
    log(&format!("hoststream: video {w}x{h} at {},{} on screen {} -> {ow}x{oh} with {enc:?}", win.x, win.y, win.out));
    let mut c = Command::new(ffmpeg());
    c.args(&a).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    no_window(&mut c);
    c.spawn().map_err(|e| format!("ffmpeg: {e}"))
}

fn no_window(c: &mut Command) {
    use std::os::windows::process::CommandExt;
    c.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
}

/// The emulator's sound (or, on Windows 10, the whole PC's) into ffmpeg's Opus, as RTP to `port`.
pub fn start_sound(_pids: &[u32], pid: u32, port: u16) -> Option<Result<(Sound, String), String>> {
    let mut c = Command::new(ffmpeg());
    c.args(["-hide_banner", "-loglevel", "error", "-f", "f32le", "-ar", "48000", "-ac", "2", "-i", "pipe:0",
        "-c:a", "libopus", "-b:a", "128k", "-application", "lowdelay", "-frame_duration", "10",
        "-payload_type", "111", "-ssrc", &AUDIO_SSRC.to_string(), "-f", "rtp", "-pkt_size", "1200"])
        .arg(format!("rtp://127.0.0.1:{port}"))
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    no_window(&mut c);
    let mut enc = match c.spawn() {
        Ok(e) => e,
        Err(e) => return Some(Err(format!("ffmpeg (sound): {e}"))),
    };
    let mut pipe = enc.stdin.take()?;
    let stop = Arc::new(AtomicBool::new(false));
    let (tx, rx) = std::sync::mpsc::channel::<Result<String, String>>();
    let st = stop.clone();
    std::thread::spawn(move || {
        let r = (|| -> Result<(), String> {
            use wasapi::*;
            let _ = initialize_mta();
            let fmt = WaveFormat::new(32, 32, SampleType::Float, 48000, 2, None);
            let e = |x: WasapiError| x.to_string();
            // the emulator's own sound (Windows 11), else everything the PC plays (Windows 10)
            let (client, from) = match AudioClient::new_application_loopback_client(pid, true).and_then(|mut c| {
                c.initialize_client(&fmt, Direction::Capture, StreamMode::EventsShared { autoconvert: true, buffer_duration_hns: 0 }, None).map(|_| c)
            }) {
                Ok(c) => (c, "the emulator (its own sound only)".to_string()),
                Err(why) => {
                    log(&format!("hoststream: no per-program sound here ({why}): recording all of this PC's sound"));
                    let dev = DeviceEnumerator::new().map_err(e)?.get_default_device(Direction::Render).map_err(e)?;
                    let mut c = dev.get_iaudioclient().map_err(e)?;
                    c.initialize_client(&fmt, Direction::Capture, StreamMode::EventsShared { autoconvert: true, buffer_duration_hns: 0 }, None).map_err(e)?;
                    (c, "all of this PC's sound (Windows 10)".to_string())
                }
            };
            let ev = client.set_get_eventhandle().map_err(e)?;
            let cap = client.get_audiocaptureclient().map_err(e)?;
            client.start_stream().map_err(e)?;
            let _ = tx.send(Ok(from));
            let mut q: std::collections::VecDeque<u8> = Default::default();
            let mut buf = vec![];
            while !st.load(Ordering::Relaxed) {
                if cap.get_next_packet_size().map_err(e)?.unwrap_or(0) > 0 {
                    cap.read_from_device_to_deque(&mut q).map_err(e)?;
                }
                if !q.is_empty() {
                    buf.clear();
                    buf.extend(q.drain(..));
                    if pipe.write_all(&buf).is_err() {
                        break;
                    }
                }
                // (loopback is quiet between sounds: no event then, so a short wait, not a stop)
                let _ = ev.wait_for_event(20);
            }
            let _ = client.stop_stream();
            Ok(())
        })();
        if let Err(why) = r {
            let _ = tx.send(Err(why));
        }
    });
    match rx.recv_timeout(Duration::from_secs(5)) {
        Ok(Ok(from)) => Some(Ok((Sound { kids: vec![enc], stop }, from))),
        Ok(Err(why)) => {
            let _ = enc.kill();
            Some(Err(format!("couldn't record the sound ({why})")))
        }
        Err(_) => {
            stop.store(true, Ordering::Relaxed);
            let _ = enc.kill();
            Some(Err("the sound recorder didn't start".into()))
        }
    }
}
