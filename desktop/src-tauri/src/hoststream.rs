//! Online play for the emulator programs (xemu, RPCS3, Cemu): the host streams.
//!
//! Those programs can't be kept in step by sharing inputs, so the host's game is the only
//! copy: its window and its sound go to every guest as a WebRTC stream, and each guest's
//! controller comes back over a data channel and turns into a virtual controller on the
//! host's PC, which the emulator sees as Player 2, 3 or 4. Guests use the site's own guest
//! page (player/Guest.svelte, netplay.js), so a browser is all a guest needs, and the
//! signaling is the same: the lobby socket's "signal" messages.
//!
//! Linux: the emulator runs on X11 (Xwayland), ffmpeg grabs its window (no screen-share
//! question) and encodes it on the graphics card where it can; PipeWire records only the
//! emulator's own sound (pw-record on its stream). ffmpeg sends both as RTP to two local
//! ports, and from there the packets go out on each guest's tracks.

use crate::config::log;
use bytes::BytesMut;
use futures_util::{SinkExt, StreamExt};
use rtc::interceptor::Registry;
use rtc::media_stream::MediaStreamTrack;
use rtc::peer_connection::configuration::interceptor_registry::register_default_interceptors;
use rtc::peer_connection::configuration::media_engine::{MediaEngine, MIME_TYPE_H264, MIME_TYPE_OPUS, MIME_TYPE_VP8};
use rtc::rtp;
use rtc::rtp_transceiver::rtp_sender::{RTCRtpCodec, RTCRtpCodingParameters, RTCRtpEncodingParameters, RtpCodecKind};
use rtc::shared::marshal::Unmarshal;
use serde_json::{json, Value};
use std::collections::HashMap;
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use tokio::sync::{mpsc, watch};
use tokio_tungstenite::tungstenite::client::IntoClientRequest;
use tokio_tungstenite::tungstenite::Message;
use webrtc::data_channel::{DataChannelEvent, RTCDataChannelInit};
use webrtc::media_stream::track_local::static_rtp::TrackLocalStaticRTP;
use webrtc::media_stream::track_local::TrackLocal;
use webrtc::peer_connection::{
    PeerConnection, PeerConnectionBuilder, PeerConnectionEventHandler, RTCConfigurationBuilder, RTCIceCandidateInit,
    RTCIceServer, RTCPeerConnectionIceEvent, RTCPeerConnectionState, RTCSessionDescription,
};

const VIDEO_SSRC: u32 = 0x5243_0001;
const AUDIO_SSRC: u32 = 0x5243_0002;

/// What a host session needs from the launch.
pub struct Start {
    pub server: String,
    pub token: String,
    pub lobby: String,
    /// the emulator program's process (its windows and sound are found from it)
    pub pid: u32,
    pub ice: Vec<String>,
}

static STOP: Mutex<Option<watch::Sender<bool>>> = Mutex::new(None);

/// Ends a session that is running (the emulator closed, or a new game starts).
pub fn stop() {
    if let Some(s) = STOP.lock().unwrap().take() {
        let _ = s.send(true);
    }
}

pub fn start(a: Start) {
    stop();
    let (tx, rx) = watch::channel(false);
    *STOP.lock().unwrap() = Some(tx);
    tauri::async_runtime::spawn(async move {
        if let Err(e) = run(a, rx).await {
            log(&format!("hoststream: {e}"));
        }
        log("hoststream: ended");
    });
}

// ---------------------------------------------------------------- the encoder

#[derive(Clone, Copy, PartialEq, Debug)]
enum Enc {
    Vaapi,
    Nvenc,
    X264,
    OpenH264,
    Vp8,
    // (Windows: AMD's, Intel's, and Media Foundation's, which every Windows PC has)
    Amf,
    Qsv,
    Mf,
}

/// The encoders tried, best first.
#[cfg(target_os = "linux")]
const ORDER: [Enc; 5] = [Enc::Vaapi, Enc::Nvenc, Enc::X264, Enc::OpenH264, Enc::Vp8];
#[cfg(windows)]
const ORDER: [Enc; 5] = [Enc::Amf, Enc::Nvenc, Enc::Qsv, Enc::Mf, Enc::X264];

impl Enc {
    fn h264(self) -> bool {
        self != Enc::Vp8
    }
    /// ffmpeg's options for this encoder after the input (scale to `w`x`h`). `gpu_in`: the
    /// frames come from the screen capture in graphics memory (Windows' ddagrab), not a test.
    fn args(self, w: u32, h: u32, gpu_in: bool) -> Vec<String> {
        let s = |v: &[&str]| v.iter().map(|x| x.to_string()).collect::<Vec<_>>();
        let dl = if gpu_in && cfg!(windows) { "hwdownload,format=bgra," } else { "" };
        let mut a = self.args_sw(w, h);
        if !dl.is_empty() {
            if let Some(i) = a.iter().position(|x| x == "-vf") {
                a[i + 1] = format!("{dl}{}", a[i + 1]);
            }
        }
        let _ = s;
        a
    }
    fn args_sw(self, w: u32, h: u32) -> Vec<String> {
        let s = |v: &[&str]| v.iter().map(|x| x.to_string()).collect::<Vec<_>>();
        match self {
            Enc::Amf => {
                let mut a = s(&["-vf"]);
                a.push(format!("scale={w}:{h},format=nv12"));
                a.extend(s(&["-c:v", "h264_amf", "-usage", "ultralowlatency", "-quality", "speed", "-rc", "cbr", "-b:v", "8M", "-g", "120", "-bf", "0", "-profile:v", "constrained_baseline"]));
                a
            }
            Enc::Qsv => {
                let mut a = s(&["-vf"]);
                a.push(format!("scale={w}:{h},format=nv12"));
                a.extend(s(&["-c:v", "h264_qsv", "-preset", "veryfast", "-b:v", "8M", "-g", "120", "-bf", "0", "-profile:v", "baseline"]));
                a
            }
            Enc::Mf => {
                let mut a = s(&["-vf"]);
                a.push(format!("scale={w}:{h},format=nv12"));
                a.extend(s(&["-c:v", "h264_mf", "-rate_control", "cbr", "-scenario", "display_remoting", "-b:v", "8M", "-g", "120", "-bf", "0"]));
                a
            }
            Enc::Vaapi => {
                let mut a = s(&["-vf"]);
                a.push(format!("format=nv12,hwupload,scale_vaapi=w={w}:h={h}"));
                a.extend(s(&["-c:v", "h264_vaapi", "-profile:v", "constrained_baseline", "-rc_mode", "CBR", "-b:v", "8M", "-maxrate", "8M", "-g", "120", "-bf", "0"]));
                a
            }
            Enc::Nvenc => {
                let mut a = s(&["-vf"]);
                a.push(format!("scale={w}:{h},format=yuv420p"));
                a.extend(s(&["-c:v", "h264_nvenc", "-preset", "p1", "-tune", "ull", "-zerolatency", "1", "-profile:v", "baseline", "-b:v", "8M", "-g", "120", "-bf", "0"]));
                a
            }
            Enc::X264 => {
                let mut a = s(&["-vf"]);
                a.push(format!("scale={w}:{h},format=yuv420p"));
                a.extend(s(&["-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-profile:v", "baseline", "-b:v", "6M", "-g", "120"]));
                a
            }
            Enc::OpenH264 => {
                let mut a = s(&["-vf"]);
                a.push(format!("scale={w}:{h},format=yuv420p"));
                a.extend(s(&["-c:v", "libopenh264", "-profile:v", "constrained_baseline", "-b:v", "6M", "-g", "120"]));
                a
            }
            Enc::Vp8 => {
                let mut a = s(&["-vf"]);
                a.push(format!("scale={w}:{h},format=yuv420p"));
                a.extend(s(&["-c:v", "libvpx", "-deadline", "realtime", "-cpu-used", "8", "-b:v", "6M", "-g", "120", "-auto-alt-ref", "0", "-error-resilient", "1"]));
                a
            }
        }
    }
    fn pre(self) -> Vec<String> {
        #[cfg(target_os = "linux")]
        if self == Enc::Vaapi {
            return vec!["-vaapi_device".into(), render_node()];
        }
        vec![]
    }
}

#[cfg(target_os = "linux")]
fn render_node() -> String {
    std::env::var("RCADE_STREAM_DRI").unwrap_or_else(|_| "/dev/dri/renderD128".into())
}

fn ffmpeg() -> String {
    if let Ok(f) = std::env::var("RCADE_FFMPEG") {
        return f;
    }
    #[cfg(windows)]
    return plat::ffmpeg_exe().to_string_lossy().into_owned();
    #[cfg(not(windows))]
    "ffmpeg".into()
}

/// The best encoder this PC's ffmpeg can actually run (tried on a few test frames).
fn pick_encoder() -> Result<Enc, String> {
    let order = ORDER;
    let forced = std::env::var("RCADE_STREAM_ENC").ok();
    let mut any_ffmpeg = false;
    for e in order {
        if forced.as_deref().is_some_and(|f| !format!("{e:?}").eq_ignore_ascii_case(f)) {
            continue;
        }
        let mut a: Vec<String> = vec!["-hide_banner".into(), "-loglevel".into(), "error".into()];
        a.extend(e.pre());
        a.extend(["-f", "lavfi", "-i", "testsrc=s=320x240:r=30", "-frames:v", "3"].map(String::from));
        a.extend(e.args(320, 240, false));
        a.extend(["-f", "null", "-"].map(String::from));
        match Command::new(ffmpeg()).args(&a).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).status() {
            Ok(s) => {
                any_ffmpeg = true;
                if s.success() {
                    return Ok(e);
                }
            }
            Err(_) => break,
        }
    }
    Err(if any_ffmpeg {
        "ffmpeg on this PC has no video encoder the stream can use".into()
    } else {
        if cfg!(windows) { "ffmpeg didn't start on this PC".into() } else { "Hosting needs ffmpeg on this PC (install it from your distribution's package manager)".into() }
    })
}

// ---------------------------------------------------------------- the emulator's window and sound

/// The emulator's window to grab.
#[derive(Clone, Copy, PartialEq, Debug)]
pub struct Win {
    pub id: u64,
    pub w: u32,
    pub h: u32,
    #[cfg(windows)]
    pub x: i32,
    #[cfg(windows)]
    pub y: i32,
    /// (Windows: which screen, as ddagrab counts them)
    #[cfg(windows)]
    pub out: u32,
}

/// What records the emulator's sound and encodes it.
pub struct Sound {
    kids: Vec<Child>,
    stop: Arc<std::sync::atomic::AtomicBool>,
}

impl Sound {
    fn end(mut self) {
        self.stop.store(true, std::sync::atomic::Ordering::Relaxed);
        for c in &mut self.kids {
            let _ = c.kill();
            let _ = c.wait();
        }
    }
}

#[cfg(target_os = "linux")]
mod plat {
    use super::*;

    pub fn alive(pid: u32) -> bool {
        std::path::Path::new(&format!("/proc/{pid}")).exists()
    }

    /// The emulator's sound: None while it has no stream yet.
    pub fn start_sound(pids: &[u32], _pid: u32, port: u16) -> Option<Result<(Sound, String), String>> {
        let t = find_sound(pids)?;
        Some(spawn_sound(&t, port).map(|(a, b)| (Sound { kids: vec![a, b], stop: Default::default() }, format!("PipeWire stream {t}"))))
    }

    /// The emulator and everything it started (an AppImage runs the program as a child).
    pub fn family(pid: u32) -> Vec<u32> {
        let mut parents: Vec<(u32, u32)> = vec![];
        if let Ok(rd) = std::fs::read_dir("/proc") {
            for e in rd.flatten() {
                let Some(p) = e.file_name().to_str().and_then(|s| s.parse::<u32>().ok()) else { continue };
                if let Ok(st) = std::fs::read_to_string(format!("/proc/{p}/stat")) {
                    // (the name in brackets may hold spaces: the fields after its ')')
                    if let Some(rest) = st.rsplit_once(')').map(|x| x.1) {
                        if let Some(pp) = rest.split_whitespace().nth(1).and_then(|s| s.parse().ok()) {
                            parents.push((p, pp));
                        }
                    }
                }
            }
        }
        let mut out = vec![pid];
        let mut i = 0;
        while i < out.len() {
            let me = out[i];
            for &(p, pp) in &parents {
                if pp == me && !out.contains(&p) {
                    out.push(p);
                }
            }
            i += 1;
        }
        out
    }

    /// The emulator's biggest visible X11 window: (id, width, height).
    pub fn find_window(pids: &[u32]) -> Option<Win> {
        use x11::xlib;
        unsafe {
            let d = xlib::XOpenDisplay(std::ptr::null());
            if d.is_null() {
                return None;
            }
            let pid_atom = xlib::XInternAtom(d, c"_NET_WM_PID".as_ptr(), xlib::True);
            let mut best: Option<Win> = None;
            let mut stack = vec![xlib::XDefaultRootWindow(d)];
            while let Some(w) = stack.pop() {
                let (mut root, mut parent) = (0, 0);
                let mut kids: *mut xlib::Window = std::ptr::null_mut();
                let mut n = 0u32;
                if xlib::XQueryTree(d, w, &mut root, &mut parent, &mut kids, &mut n) != 0 && !kids.is_null() {
                    stack.extend(std::slice::from_raw_parts(kids, n as usize));
                    xlib::XFree(kids as *mut _);
                }
                if pid_atom == 0 {
                    continue;
                }
                let (mut ty, mut fmt, mut items, mut after) = (0, 0, 0, 0);
                let mut prop: *mut u8 = std::ptr::null_mut();
                let ok = xlib::XGetWindowProperty(d, w, pid_atom, 0, 1, xlib::False, xlib::XA_CARDINAL, &mut ty, &mut fmt, &mut items, &mut after, &mut prop);
                if ok != 0 || prop.is_null() || items == 0 {
                    if !prop.is_null() {
                        xlib::XFree(prop as *mut _);
                    }
                    continue;
                }
                let wpid = *(prop as *const std::os::raw::c_ulong) as u32;
                xlib::XFree(prop as *mut _);
                if !pids.contains(&wpid) {
                    continue;
                }
                let mut at: xlib::XWindowAttributes = std::mem::zeroed();
                if xlib::XGetWindowAttributes(d, w, &mut at) == 0 || at.map_state != xlib::IsViewable {
                    continue;
                }
                let (ww, hh) = (at.width as u32, at.height as u32);
                if ww >= 160 && hh >= 120 && best.is_none_or(|b| ww * hh > b.w * b.h) {
                    best = Some(Win { id: w as u64, w: ww, h: hh });
                }
            }
            xlib::XCloseDisplay(d);
            best
        }
    }

    /// The emulator's sound stream in PipeWire (its object.serial, for pw-record --target).
    fn find_sound(pids: &[u32]) -> Option<String> {
        let out = Command::new("pw-dump").stdin(Stdio::null()).stderr(Stdio::null()).output().ok()?;
        let v: Value = serde_json::from_slice(&out.stdout).ok()?;
        for o in v.as_array()? {
            let p = &o["info"]["props"];
            if !p["media.class"].as_str().unwrap_or("").starts_with("Stream/Output/Audio") {
                continue;
            }
            let pid = p["application.process.id"].as_u64().or_else(|| p["application.process.id"].as_str().and_then(|s| s.parse().ok()));
            if pid.is_some_and(|x| pids.contains(&(x as u32))) {
                return p["object.serial"].as_u64().map(|s| s.to_string()).or_else(|| o["id"].as_u64().map(|s| s.to_string()));
            }
        }
        None
    }

    /// ffmpeg grabbing the window and sending video RTP to `port`.
    pub fn spawn_video(enc: Enc, win: &Win, port: u16) -> Result<Child, String> {
        let (w, h) = (win.w, win.h);
        // at most 720 lines (guests' downloads; the emulators draw 480 or 720 natively)
        let (ow, oh) = if h > 720 { (((w * 720 / h) + 1) & !1, 720) } else { (w & !1, h & !1) };
        let display = std::env::var("DISPLAY").unwrap_or_else(|_| ":0".into());
        let mut a: Vec<String> = ["-hide_banner", "-loglevel", "error", "-nostdin"].map(String::from).to_vec();
        a.extend(enc.pre());
        a.extend(["-fflags", "nobuffer", "-f", "x11grab", "-draw_mouse", "0", "-framerate", "60"].map(String::from));
        a.extend(["-window_id".into(), format!("{:#x}", win.id), "-i".into(), display]);
        a.extend(enc.args(ow, oh, false));
        if enc.h264() {
            a.extend(["-bsf:v", "dump_extra=freq=keyframe"].map(String::from));
        }
        a.extend(["-payload_type", "96", "-ssrc"].map(String::from));
        a.push(VIDEO_SSRC.to_string());
        a.extend(["-f", "rtp", "-pkt_size", "1200"].map(String::from));
        a.push(format!("rtp://127.0.0.1:{port}"));
        log(&format!("hoststream: video {w}x{h} -> {ow}x{oh} with {enc:?}"));
        Command::new(ffmpeg()).args(&a).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::piped()).spawn().map_err(|e| format!("ffmpeg: {e}"))
    }

    /// pw-record on the emulator's stream into ffmpeg's Opus, as RTP to `port`.
    fn spawn_sound(target: &str, port: u16) -> Result<(Child, Child), String> {
        let mut rec = Command::new("pw-record")
            .args(["--target", target, "--rate", "48000", "--channels", "2", "--format", "s16", "-"])
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|e| format!("pw-record: {e}"))?;
        let pcm = rec.stdout.take().ok_or("pw-record gave no output")?;
        let enc = Command::new(ffmpeg())
            .args(["-hide_banner", "-loglevel", "error", "-f", "s16le", "-ar", "48000", "-ac", "2", "-i", "pipe:0",
                "-c:a", "libopus", "-b:a", "128k", "-application", "lowdelay", "-frame_duration", "10",
                "-payload_type", "111", "-ssrc", &AUDIO_SSRC.to_string(), "-f", "rtp", "-pkt_size", "1200"])
            .arg(format!("rtp://127.0.0.1:{port}"))
            .stdin(Stdio::from(pcm))
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|e| format!("ffmpeg (sound): {e}"))?;
        Ok((rec, enc))
    }
}

#[cfg(windows)]
#[path = "hoststream_win.rs"]
mod plat;

use plat::*;

fn kill(c: &mut Option<Child>) {
    if let Some(mut c) = c.take() {
        let _ = c.kill();
        let _ = c.wait();
    }
}

// ---------------------------------------------------------------- guests

struct Peer {
    pc: Arc<dyn PeerConnection>,
    video: Arc<TrackLocalStaticRTP>,
    audio: Arc<TrackLocalStaticRTP>,
    sid: String,
    slot: u8,
    started: Instant,
    connected: bool,
}

enum Ev {
    Signal(u64, Value),
    Ice(u64, String, Value),
    State(u64, String, RTCPeerConnectionState),
    Input(u8, Vec<(u32, i32)>),
}

struct Handler {
    uid: u64,
    sid: String,
    tx: mpsc::UnboundedSender<Ev>,
}

#[async_trait::async_trait]
impl PeerConnectionEventHandler for Handler {
    async fn on_ice_candidate(&self, e: RTCPeerConnectionIceEvent) {
        if let Ok(c) = e.candidate.to_json() {
            let _ = self.tx.send(Ev::Ice(self.uid, self.sid.clone(), json!({ "candidate": c.candidate, "sdpMid": c.sdp_mid, "sdpMLineIndex": c.sdp_mline_index })));
        }
    }
    async fn on_connection_state_change(&self, s: RTCPeerConnectionState) {
        let _ = self.tx.send(Ev::State(self.uid, self.sid.clone(), s));
    }
}

fn codec(enc: Enc) -> RTCRtpCodec {
    if enc.h264() {
        RTCRtpCodec {
            mime_type: MIME_TYPE_H264.to_owned(),
            clock_rate: 90000,
            channels: 0,
            sdp_fmtp_line: "level-asymmetry-allowed=1;packetization-mode=1;profile-level-id=42e01f".to_owned(),
            rtcp_feedback: vec![],
        }
    } else {
        RTCRtpCodec { mime_type: MIME_TYPE_VP8.to_owned(), clock_rate: 90000, channels: 0, sdp_fmtp_line: String::new(), rtcp_feedback: vec![] }
    }
}

fn opus() -> RTCRtpCodec {
    RTCRtpCodec { mime_type: MIME_TYPE_OPUS.to_owned(), clock_rate: 48000, channels: 2, sdp_fmtp_line: "minptime=10;useinbandfec=1;stereo=1".to_owned(), rtcp_feedback: vec![] }
}

fn track(kind: RtpCodecKind, ssrc: u32, c: RTCRtpCodec) -> Arc<TrackLocalStaticRTP> {
    Arc::new(TrackLocalStaticRTP::new(MediaStreamTrack::new(
        "rcade".to_string(),
        format!("rcade-{kind}"),
        format!("rcade-{kind}"),
        kind,
        vec![RTCRtpEncodingParameters {
            rtp_coding_parameters: RTCRtpCodingParameters { ssrc: Some(ssrc), ..Default::default() },
            codec: c,
            ..Default::default()
        }],
    )))
}

async fn new_peer(uid: u64, slot: u8, enc: Enc, ice: &[String], tx: &mpsc::UnboundedSender<Ev>) -> Result<(Peer, Value), String> {
    let e = |x: webrtc::error::Error| x.to_string();
    let mut me = MediaEngine::default();
    // only the two codecs ffmpeg sends, under the payload numbers it uses (96, 111): the
    // packets then go out as they come
    use rtc::rtp_transceiver::rtp_sender::RTCRtpCodecParameters;
    let mut vc = codec(enc);
    vc.rtcp_feedback = vec![
        rtc::rtp_transceiver::rtp_sender::RTCPFeedback { typ: "nack".into(), parameter: String::new() },
        rtc::rtp_transceiver::rtp_sender::RTCPFeedback { typ: "nack".into(), parameter: "pli".into() },
    ];
    me.register_codec(RTCRtpCodecParameters { rtp_codec: vc, payload_type: 96, ..Default::default() }, RtpCodecKind::Video).map_err(|x| x.to_string())?;
    me.register_codec(RTCRtpCodecParameters { rtp_codec: opus(), payload_type: 111, ..Default::default() }, RtpCodecKind::Audio).map_err(|x| x.to_string())?;
    let registry = register_default_interceptors(Registry::new(), &mut me).map_err(|x| x.to_string())?;
    let sid: String = format!("{:08x}", rand_u32());
    let servers = if ice.is_empty() { vec![] } else { vec![RTCIceServer { urls: ice.to_vec(), ..Default::default() }] };
    let pc = PeerConnectionBuilder::new()
        .with_configuration(RTCConfigurationBuilder::new().with_ice_servers(servers).build())
        .with_media_engine(me)
        .with_interceptor_registry(registry)
        .with_handler(Arc::new(Handler { uid, sid: sid.clone(), tx: tx.clone() }))
        .with_udp_addrs(vec!["0.0.0.0:0".to_string()])
        .build()
        .await
        .map_err(e)?;
    let pc: Arc<dyn PeerConnection> = Arc::new(pc);
    let video = track(RtpCodecKind::Video, VIDEO_SSRC, codec(enc));
    let audio = track(RtpCodecKind::Audio, AUDIO_SSRC, opus());
    pc.add_track(video.clone() as Arc<dyn TrackLocal>).await.map_err(e)?;
    pc.add_track(audio.clone() as Arc<dyn TrackLocal>).await.map_err(e)?;
    // the guest's controller (netplay.js: {"s": [[index, value], ...]})
    let dc = pc.create_data_channel("input", Some(RTCDataChannelInit { ordered: true, ..Default::default() })).await.map_err(e)?;
    let itx = tx.clone();
    tokio::spawn(async move {
        while let Some(ev) = dc.poll().await {
            match ev {
                DataChannelEvent::OnMessage(m) => {
                    let v: Value = serde_json::from_slice(&m.data).unwrap_or_default();
                    let pairs: Vec<(u32, i32)> = v["s"].as_array().map(|a| a.iter().filter_map(|p| Some((p[0].as_u64()? as u32, p[1].as_i64()? as i32))).collect()).unwrap_or_default();
                    if !pairs.is_empty() {
                        let _ = itx.send(Ev::Input(slot, pairs));
                    }
                }
                DataChannelEvent::OnClose => break,
                _ => {}
            }
        }
    });
    let offer = pc.create_offer(None).await.map_err(e)?;
    pc.set_local_description(offer.clone()).await.map_err(e)?;
    let msg = json!({ "offer": { "type": "offer", "sdp": offer.sdp }, "sid": sid });
    Ok((Peer { pc, video, audio, sid, slot, started: Instant::now(), connected: false }, msg))
}

fn rand_u32() -> u32 {
    use std::hash::{BuildHasher, Hasher};
    let mut h = std::collections::hash_map::RandomState::new().build_hasher();
    h.write_u128(std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_nanos());
    h.finish() as u32
}

// ---------------------------------------------------------------- the session

async fn run(a: Start, mut stop: watch::Receiver<bool>) -> Result<(), String> {
    let vsock = tokio::net::UdpSocket::bind("127.0.0.1:0").await.map_err(|e| e.to_string())?;
    let asock = tokio::net::UdpSocket::bind("127.0.0.1:0").await.map_err(|e| e.to_string())?;
    let (vport, aport) = (vsock.local_addr().unwrap().port(), asock.local_addr().unwrap().port());

    // the lobby socket, as a game page: "attach", then "signal" both ways
    let base = a.server.trim_end_matches('/').replacen("https://", "wss://", 1).replacen("http://", "ws://", 1);
    let mut req = format!("{base}/api/ws").into_client_request().map_err(|e| e.to_string())?;
    if let Ok(v) = format!("Bearer {}", a.token).parse() {
        req.headers_mut().insert("Authorization", v);
    }
    let (ws, _) = tokio::time::timeout(Duration::from_secs(15), tokio_tungstenite::connect_async(req))
        .await
        .map_err(|_| "the server didn't answer".to_string())?
        .map_err(|e| format!("couldn't reach the server: {e}"))?;
    let (mut wtx, mut wrx) = ws.split();
    wtx.send(Message::text(json!({ "t": "attach", "lobby": a.lobby, "tab": "app-host" }).to_string())).await.map_err(|e| e.to_string())?;

    // (what goes wrong is said in the lobby's chat, where the guests are waiting)
    #[cfg(windows)]
    {
        let say = |t: String| Message::text(json!({ "t": "chat", "text": t }).to_string());
        if !plat::ffmpeg_exe().exists() {
            let _ = wtx.send(say("⏳ Getting the stream ready (a one-time download)…".into())).await;
            if let Err(e) = plat::fetch_ffmpeg().await {
                let _ = wtx.send(say(format!("⚠ The stream can't start on my PC: {e}."))).await;
                return Err(e);
            }
        }
        if !crate::vpad_win::driver_ready() {
            let http = reqwest::Client::new();
            match crate::vpad_win::offer_install(&http).await {
                Ok(true) => log("hoststream: ViGEmBus installed"),
                Ok(false) => { let _ = wtx.send(say("ℹ Guests can watch but not play: I didn't install the controller driver.".into())).await; }
                Err(e) => { let _ = wtx.send(say(format!("⚠ Guests can watch but not play: {e}."))).await; }
            }
        }
    }
    let enc = match tokio::task::spawn_blocking(pick_encoder).await.map_err(|e| e.to_string())? {
        Ok(e) => e,
        Err(e) => {
            let _ = wtx.send(Message::text(json!({ "t": "chat", "text": format!("⚠ The stream can't start on my PC: {e}.") }).to_string())).await;
            return Err(e);
        }
    };
    log(&format!("hoststream: lobby {}, encoder {enc:?}", a.lobby));

    let (tx, mut rx) = mpsc::unbounded_channel::<Ev>();
    let peers: Arc<tokio::sync::Mutex<HashMap<u64, Peer>>> = Default::default();

    // RTP from ffmpeg out to every guest's tracks
    for (sock, video) in [(vsock, true), (asock, false)] {
        let peers = peers.clone();
        let mut stop = stop.clone();
        tokio::spawn(async move {
            let mut buf = vec![0u8; 2048];
            let (mut warned, mut sent) = (false, 0u64);
            loop {
                let n = tokio::select! {
                    r = sock.recv(&mut buf) => match r { Ok(n) => n, Err(_) => break },
                    _ = stop.changed() => break,
                };
                let mut b = BytesMut::from(&buf[..n]);
                let Ok(pkt) = rtp::Packet::unmarshal(&mut b) else { continue };
                let tracks: Vec<_> = peers.lock().await.values().filter(|p| p.connected).map(|p| if video { p.video.clone() } else { p.audio.clone() }).collect();
                for t in tracks {
                    if let Err(e) = t.write_rtp_with_extensions(pkt.clone(), &[]).await {
                        if !warned {
                            warned = true;
                            log(&format!("hoststream: {} packets aren't going out: {e}", if video { "video" } else { "sound" }));
                        }
                    }
                }
                sent += 1;
                if sent == 1 || sent == 1000 {
                    log(&format!("hoststream: {sent} {} packet(s) from the encoder", if video { "video" } else { "sound" }));
                }
            }
        });
    }

    let mut win: Option<Win> = None;
    let mut vproc: Option<Child> = None;
    let mut sproc: Option<Sound> = None;
    let mut sound_tries = 0;
    #[cfg(target_os = "linux")]
    let mut pads = crate::vpad::Pads::default();
    #[cfg(windows)]
    let mut pads = crate::vpad_win::Pads::default();
    let mut tick = tokio::time::interval(Duration::from_millis(1000));
    let mut restart_video = false;
    let debug = std::env::var_os("RCADE_STREAM_DEBUG").is_some();

    let result = loop {
        tokio::select! {
            _ = stop.changed() => break Ok(()),
            _ = tick.tick() => {
                // the emulator gone: the session ends with it
                if !alive(a.pid) {
                    break Ok(());
                }
                let pids = family(a.pid);
                let now = tokio::task::spawn_blocking({ let p = pids.clone(); move || find_window(&p) }).await.ok().flatten();
                if now != win || restart_video {
                    restart_video = false;
                    kill(&mut vproc);
                    win = now;
                    if let Some(w) = win.as_ref() {
                        match spawn_video(enc, w, vport) {
                            Ok(c) => vproc = Some(c),
                            Err(e) => log(&format!("hoststream: {e}")),
                        }
                    }
                } else if let Some(c) = vproc.as_mut() {
                    if let Ok(Some(st)) = c.try_wait() {
                        log(&format!("hoststream: the video encoder stopped ({st}), starting again"));
                        vproc = None;
                        win = None;
                    }
                }
                if sproc.is_none() && sound_tries < 120 {
                    sound_tries += 1;
                    if let Some(r) = start_sound(&pids, a.pid, aport) {
                        match r {
                            Ok((p, from)) => {
                                log(&format!("hoststream: sound from {from}"));
                                // (Windows 10 can only record the whole PC's sound: the host should know)
                                if from.starts_with("all of this PC") {
                                    let _ = wtx.send(Message::text(json!({ "t": "chat", "text": "ℹ Windows 10 sends my whole PC's sound to guests (Windows 11 sends only the game's)." }).to_string())).await;
                                }
                                sproc = Some(p)
                            }
                            Err(e) => { log(&format!("hoststream: {e}")); sound_tries = 120 }
                        }
                    }
                }
            }
            m = wrx.next() => match m {
                Some(Ok(Message::Text(t))) => {
                    let v: Value = serde_json::from_str(&t).unwrap_or_default();
                    if v["t"] == "signal" {
                        let from = v["from"].as_u64().unwrap_or(0);
                        let _ = tx.send(Ev::Signal(from, v["data"].clone()));
                    }
                }
                Some(Ok(Message::Close(_))) | None | Some(Err(_)) => break Err("the lobby connection closed".to_string()),
                _ => {}
            },
            Some(ev) = rx.recv() => match ev {
                Ev::Signal(from, d) => {
                    let mut ps = peers.lock().await;
                    if d["hello"].as_bool() == Some(true) {
                        let slot = d["slot"].as_u64().unwrap_or(1).clamp(1, 3) as u8;
                        if let Some(p) = ps.get(&from) {
                            if p.connected || p.started.elapsed() < Duration::from_secs(15) {
                                continue;
                            }
                        }
                        if let Some(old) = ps.remove(&from) {
                            pads.release(old.slot);
                            let _ = old.pc.close().await;
                        }
                        match new_peer(from, slot, enc, &a.ice, &tx).await {
                            Ok((p, offer)) => {
                                log(&format!("hoststream: guest {from} knocks for player {}", slot + 1));
                                ps.insert(from, p);
                                let _ = wtx.send(Message::text(json!({ "t": "signal", "to": from, "data": offer }).to_string())).await;
                            }
                            Err(e) => log(&format!("hoststream: couldn't make a connection for guest {from}: {e}")),
                        }
                    } else if let Some(p) = ps.get(&from) {
                        if d["sid"].as_str().is_some_and(|s| s != p.sid) {
                            continue;
                        }
                        if let Some(ans) = d.get("answer") {
                            let sdp = ans["sdp"].as_str().unwrap_or("").to_string();
                            match RTCSessionDescription::answer(sdp) {
                                Ok(desc) => if let Err(e) = p.pc.set_remote_description(desc).await { log(&format!("hoststream: guest {from}'s answer: {e}")) },
                                Err(e) => log(&format!("hoststream: guest {from}'s answer: {e}")),
                            }
                        } else if let Some(c) = d.get("candidate") {
                            let cand = c["candidate"].as_str().unwrap_or("").to_string();
                            if !cand.is_empty() {
                                let _ = p.pc.add_ice_candidate(RTCIceCandidateInit {
                                    candidate: cand,
                                    sdp_mid: c["sdpMid"].as_str().map(String::from),
                                    sdp_mline_index: c["sdpMLineIndex"].as_u64().map(|x| x as u16),
                                    ..Default::default()
                                }).await;
                            }
                        } else if d["bye"].as_bool() == Some(true) {
                            if let Some(old) = ps.remove(&from) {
                                log(&format!("hoststream: guest {from} left"));
                                pads.release(old.slot);
                                let _ = old.pc.close().await;
                            }
                        }
                    }
                }
                Ev::Ice(to, sid, c) => {
                    let _ = wtx.send(Message::text(json!({ "t": "signal", "to": to, "data": { "candidate": c, "sid": sid } }).to_string())).await;
                }
                Ev::State(uid, sid, s) => {
                    let mut ps = peers.lock().await;
                    let Some(p) = ps.get_mut(&uid) else { continue };
                    if p.sid != sid { continue; }
                    log(&format!("hoststream: guest {uid}: {s}"));
                    match s {
                        RTCPeerConnectionState::Connected => {
                            p.connected = true;
                            // a fresh key frame for the new guest: the encoder starts over
                            restart_video = true;
                        }
                        RTCPeerConnectionState::Failed | RTCPeerConnectionState::Closed => {
                            let slot = p.slot;
                            ps.remove(&uid);
                            pads.release(slot);
                        }
                        RTCPeerConnectionState::Disconnected => pads.release(p.slot),
                        _ => {}
                    }
                }
                Ev::Input(slot, pairs) => {
                    if debug {
                        log(&format!("hoststream: player {} input {pairs:?}", slot + 1));
                    }
                    if let Some(e) = pads.input(slot, &pairs) {
                        let _ = wtx.send(Message::text(json!({ "t": "chat", "text": format!("⚠ Guests can watch but not play: {e}.") }).to_string())).await;
                    }
                }
            },
        }
    };

    kill(&mut vproc);
    if let Some(snd) = sproc.take() {
        snd.end();
    }
    for (uid, p) in peers.lock().await.drain() {
        let _ = wtx.send(Message::text(json!({ "t": "signal", "to": uid, "data": { "bye": true } }).to_string())).await;
        let _ = p.pc.close().await;
    }
    let _ = wtx.close().await;
    result
}
