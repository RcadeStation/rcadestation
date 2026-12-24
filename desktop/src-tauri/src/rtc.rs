//! WebRTC data channels for the page, on Linux.
//!
//! WebKitGTK as the distros build it has no WebRTC (no `RTCPeerConnection`), and
//! netplay, the link cable and watching all talk over WebRTC data channels. Here
//! the app keeps the connections itself (webrtc-rs, which speaks to browsers like
//! any other peer) and the page gets a stand-in `RTCPeerConnection` (ui/bridge.js)
//! that drives them through these commands. Only data channels: the old
//! video-streaming host mode isn't used by the app.
//!
//! Everything a connection reports (its ICE candidates, state, the channels the
//! other side opens, and their messages) comes back on one ordered Tauri channel.

use base64::Engine as _;
use serde_json::{json, Value};
use std::collections::HashMap;
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::{Arc, Mutex, OnceLock};
use tauri::ipc::Channel;
use webrtc::data_channel::{DataChannel, DataChannelEvent, RTCDataChannelInit};
use webrtc::peer_connection::{
    PeerConnection, PeerConnectionBuilder, PeerConnectionEventHandler, RTCConfigurationBuilder,
    RTCIceCandidateInit, RTCIceServer, RTCPeerConnectionIceEvent, RTCPeerConnectionState,
    RTCSessionDescription, StatsSelector,
};

type Pc = Arc<dyn PeerConnection>;
type Dc = Arc<dyn DataChannel>;

#[derive(Default)]
struct Reg {
    pcs: HashMap<u32, Pc>,
    dcs: HashMap<u32, (u32, Dc)>, // channel -> (its connection, it)
}

fn reg() -> &'static Mutex<Reg> {
    static R: OnceLock<Mutex<Reg>> = OnceLock::new();
    R.get_or_init(Default::default)
}
static NEXT: AtomicU32 = AtomicU32::new(1);

fn b64() -> base64::engine::GeneralPurpose {
    base64::engine::general_purpose::STANDARD
}

/// Pass a channel's events on to the page until it closes.
fn pump(pc: u32, ch: u32, dc: Dc, out: Channel<Value>) {
    tauri::async_runtime::spawn(async move {
        crate::config::log(&format!("rtc {pc}: channel {ch} pump on"));
        while let Some(ev) = dc.poll().await {
            let m = match ev {
                DataChannelEvent::OnOpen => json!({ "t": "open", "ch": ch }),
                DataChannelEvent::OnClose => {
                    let _ = out.send(json!({ "t": "close", "ch": ch }));
                    break;
                }
                DataChannelEvent::OnMessage(msg) => {
                    if msg.is_string {
                        json!({ "t": "msg", "ch": ch, "s": String::from_utf8_lossy(&msg.data) })
                    } else {
                        json!({ "t": "msg", "ch": ch, "b": b64().encode(&msg.data) })
                    }
                }
                _ => continue,
            };
            if let Err(e) = out.send(m) {
                crate::config::log(&format!("rtc {pc}: channel {ch}: couldn't pass a message to the page: {e}"));
                break;
            }
        }
        crate::config::log(&format!("rtc {pc}: channel {ch} pump off"));
        if let Ok(mut r) = reg().lock() {
            if r.dcs.get(&ch).map(|d| d.0) == Some(pc) {
                r.dcs.remove(&ch);
            }
        }
    });
}

struct Handler {
    id: u32,
    out: Channel<Value>,
}

#[async_trait::async_trait]
impl PeerConnectionEventHandler for Handler {
    async fn on_ice_candidate(&self, e: RTCPeerConnectionIceEvent) {
        if let Ok(c) = e.candidate.to_json() {
            crate::config::log(&format!("rtc {}: our candidate {}", self.id, c.candidate));
            let _ = self.out.send(json!({ "t": "ice", "c": { "candidate": c.candidate, "sdpMid": c.sdp_mid, "sdpMLineIndex": c.sdp_mline_index } }));
        }
    }
    async fn on_connection_state_change(&self, s: RTCPeerConnectionState) {
        crate::config::log(&format!("rtc {}: {}", self.id, s));
        let _ = self.out.send(json!({ "t": "state", "s": s.to_string().to_lowercase() }));
    }
    async fn on_data_channel(&self, dc: Dc) {
        let ch = NEXT.fetch_add(1, Ordering::Relaxed);
        let label = dc.label().await.unwrap_or_default();
        let ordered = dc.ordered().await.unwrap_or(true);
        reg().lock().unwrap().dcs.insert(ch, (self.id, dc.clone()));
        let _ = self.out.send(json!({ "t": "dc", "ch": ch, "label": label, "ordered": ordered }));
        pump(self.id, ch, dc, self.out.clone());
    }
}

fn pc(id: u32) -> Result<Pc, String> {
    reg().lock().unwrap().pcs.get(&id).cloned().ok_or_else(|| "connection closed".into())
}
fn dc(id: u32) -> Result<Dc, String> {
    reg().lock().unwrap().dcs.get(&id).map(|d| d.1.clone()).ok_or_else(|| "channel closed".into())
}
fn err(e: impl std::fmt::Display) -> String {
    e.to_string()
}

#[tauri::command]
pub async fn rtc_new(ice: Vec<String>, events: Channel<Value>) -> Result<u32, String> {
    let id = NEXT.fetch_add(1, Ordering::Relaxed);
    // (testing: RCADE_RTC_NO_STUN=1 offers only this computer's own addresses)
    let ice = if cfg!(debug_assertions) && std::env::var_os("RCADE_RTC_NO_STUN").is_some() { vec![] } else { ice };
    let servers = if ice.is_empty() { vec![] } else { vec![RTCIceServer { urls: ice, ..Default::default() }] };
    let conn = PeerConnectionBuilder::new()
        .with_configuration(RTCConfigurationBuilder::new().with_ice_servers(servers).build())
        .with_handler(Arc::new(Handler { id, out: events }))
        .with_udp_addrs(vec!["0.0.0.0:0".to_string()])
        .build()
        .await
        .map_err(err)?;
    reg().lock().unwrap().pcs.insert(id, Arc::new(conn));
    crate::config::log(&format!("rtc {id}: new connection"));
    Ok(id)
}

#[tauri::command]
pub async fn rtc_channel(pc_id: u32, label: String, ordered: bool, max_retransmits: Option<u16>, events: Channel<Value>) -> Result<u32, String> {
    let p = pc(pc_id)?;
    let init = RTCDataChannelInit { ordered, max_retransmits, ..Default::default() };
    let d = p.create_data_channel(&label, Some(init)).await.map_err(err)?;
    let ch = NEXT.fetch_add(1, Ordering::Relaxed);
    reg().lock().unwrap().dcs.insert(ch, (pc_id, d.clone()));
    pump(pc_id, ch, d, events);
    Ok(ch)
}

/// "offer" or "answer": the description made, already set as the local one.
#[tauri::command]
pub async fn rtc_describe(pc_id: u32, kind: String) -> Result<Value, String> {
    let p = pc(pc_id)?;
    let d = if kind == "offer" { p.create_offer(None).await } else { p.create_answer(None).await }.map_err(err)?;
    p.set_local_description(d.clone()).await.map_err(err)?;
    Ok(json!({ "type": kind, "sdp": d.sdp }))
}

#[tauri::command]
pub async fn rtc_remote(pc_id: u32, kind: String, sdp: String) -> Result<(), String> {
    let p = pc(pc_id)?;
    crate::config::log(&format!("rtc {pc_id}: their {kind}"));
    let d = if kind == "offer" { RTCSessionDescription::offer(sdp) } else { RTCSessionDescription::answer(sdp) }.map_err(err)?;
    p.set_remote_description(d).await.map_err(|e| { crate::config::log(&format!("rtc {pc_id}: their {kind} refused: {e}")); err(e) })
}

#[tauri::command]
pub async fn rtc_candidate(pc_id: u32, candidate: String, sdp_mid: Option<String>, sdp_mline_index: Option<u16>) -> Result<(), String> {
    if candidate.is_empty() {
        return Ok(()); // (end of candidates)
    }
    let p = pc(pc_id)?;
    crate::config::log(&format!("rtc {pc_id}: their candidate {candidate}"));
    p.add_ice_candidate(RTCIceCandidateInit { candidate, sdp_mid, sdp_mline_index, ..Default::default() }).await
        .map_err(|e| { crate::config::log(&format!("rtc {pc_id}: their candidate refused: {e}")); err(e) })
}

/// One message to send: text, or bytes in base64.
#[derive(serde::Deserialize)]
pub struct Msg {
    s: Option<String>,
    b: Option<String>,
}

/// Messages for one channel, sent in order (the page batches what piles up
/// while the previous batch is going out).
#[tauri::command]
pub async fn rtc_send(ch: u32, msgs: Vec<Msg>) -> Result<(), String> {
    let d = dc(ch)?;
    for m in msgs {
        match (m.s, m.b) {
            (Some(s), _) => d.send_text(&s).await.map_err(err)?,
            (_, Some(b)) => {
                let bytes = b64().decode(b).map_err(err)?;
                d.send(bytes::BytesMut::from(&bytes[..])).await.map_err(err)?
            }
            _ => {}
        }
    }
    Ok(())
}

#[tauri::command]
pub async fn rtc_close_channel(ch: u32) -> Result<(), String> {
    let d = reg().lock().unwrap().dcs.remove(&ch).map(|d| d.1);
    if let Some(d) = d {
        let _ = d.close().await;
    }
    Ok(())
}

#[tauri::command]
pub async fn rtc_close(pc_id: u32) -> Result<(), String> {
    let p = {
        let mut r = reg().lock().unwrap();
        r.dcs.retain(|_, d| d.0 != pc_id);
        r.pcs.remove(&pc_id)
    };
    if let Some(p) = p {
        let _ = p.close().await;
    }
    Ok(())
}

/// The round trip of the pair in use, in seconds (for the page's getStats()).
#[tauri::command]
pub async fn rtc_rtt(pc_id: u32) -> Result<Option<f64>, String> {
    let p = pc(pc_id)?;
    let rep = p.get_stats(std::time::Instant::now(), StatsSelector::None).await;
    let rtt = rep.candidate_pairs().filter(|c| c.nominated).map(|c| c.current_round_trip_time).find(|t| *t > 0.0);
    Ok(rtt)
}
