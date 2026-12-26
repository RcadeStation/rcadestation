//! LAN Play for cores with libretro's netpacket interface (RETRO_ENVIRONMENT_SET_NETPACKET_INTERFACE,
//! 78): Nintendo DS local wireless through melonDS DS. RetroArch carries such packets between its
//! netplay players; here the lobby's relay on the server does (backend/app/netpacket.py), over one
//! websocket per player, so nobody needs an open port.
//!
//! The core's calls (start, receive, connected, disconnected, poll, stop) are made on the engine's
//! thread, before each frame (tick) and while the core waits for packets (its poll_receive). The
//! websocket runs on the app's tokio runtime; packets cross through channels.

use futures_util::{SinkExt, StreamExt};
use std::ffi::{c_int, c_void};
use std::sync::mpsc;
use std::sync::Mutex;
use tokio::sync::{mpsc as tmpsc, watch};
use tokio_tungstenite::tungstenite::{client::IntoClientRequest, Message};

pub const ENV_SET_NETPACKET_INTERFACE: std::ffi::c_uint = 78;

type SendFn = unsafe extern "C" fn(c_int, *const c_void, usize, u16);
type PollFn = unsafe extern "C" fn();

#[repr(C)]
#[derive(Clone, Copy)]
pub struct Callback {
    start: Option<unsafe extern "C" fn(u16, SendFn, PollFn)>,
    receive: Option<unsafe extern "C" fn(*const c_void, usize, u16)>,
    stop: Option<unsafe extern "C" fn()>,
    poll: Option<unsafe extern "C" fn()>,
    connected: Option<unsafe extern "C" fn(u16) -> bool>,
    disconnected: Option<unsafe extern "C" fn(u16)>,
    protocol_version: *const std::ffi::c_char,
}
unsafe impl Send for Callback {}

enum Event {
    You(u16),
    Join(u16),
    Leave(u16),
    Packet(u16, Vec<u8>),
    Closed,
}

/// The core's callbacks (set while the game loads).
static CB: Mutex<Option<Callback>> = Mutex::new(None);
/// What the relay sent (taken on the engine's thread).
static RX: Mutex<Option<mpsc::Receiver<Event>>> = Mutex::new(None);
/// What the core sends (to the websocket task).
static TX: Mutex<Option<tmpsc::UnboundedSender<Vec<u8>>>> = Mutex::new(None);
/// The relay connection of the game that runs now (one at a time, as games are).
static STOP: Mutex<Option<watch::Sender<bool>>> = Mutex::new(None);
/// The session as the core sees it: started (with our client id), and players connected.
static SESSION: Mutex<Option<u16>> = Mutex::new(None);
/// A packet came in since the engine last looked (see host_waiting)
// (counts for the log, every 10 s: packets out and in)
static SENT: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
static GOT: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
static LOGGED: Mutex<Option<std::time::Instant>> = Mutex::new(None);
static ARRIVED: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

/// A client's console has a packet from the others waiting: the engine runs its next frame now
/// instead of sleeping out the frame. A DS answers the host's wireless packets only while it
/// runs, and the host waits just 25 ms for each answer: a client sleeping between frames on its
/// own schedule fell behind the host's console clock, its answers came late and races broke.
/// So clients keep pace with the host (whose frames stay paced), as a real DS does.
pub fn client_woken() -> bool {
    matches!(*SESSION.lock().unwrap(), Some(id) if id != 0) && ARRIVED.swap(false, std::sync::atomic::Ordering::AcqRel)
}

/// SET_NETPACKET_INTERFACE: the core can play over a network.
pub unsafe fn set_interface(data: *const c_void) -> bool {
    if data.is_null() {
        *CB.lock().unwrap() = None;
        return true;
    }
    let cb = unsafe { *(data as *const Callback) };
    if cb.start.is_none() || cb.receive.is_none() {
        return false;
    }
    *CB.lock().unwrap() = Some(cb);
    true
}

/// Connect to the lobby's relay; the core hears it at its next frame.
pub async fn open(server: &str, lobby: &str, token: &str) -> Result<(), String> {
    close();
    let base = server.trim_end_matches('/').replacen("https://", "wss://", 1).replacen("http://", "ws://", 1);
    let mut req = format!("{base}/api/lobbies/{lobby}/netpacket").into_client_request().map_err(|e| e.to_string())?;
    if let Ok(v) = format!("Bearer {token}").parse() {
        req.headers_mut().insert("Authorization", v);
    }
    let connect = tokio_tungstenite::connect_async_with_config(req, None, true); // (no Nagle: every packet waits on a reply)
    let ws = match tokio::time::timeout(std::time::Duration::from_secs(15), connect).await {
        Ok(Ok((ws, _))) => ws,
        Ok(Err(e)) => return Err(format!("Couldn't reach the server for LAN Play ({e})")),
        Err(_) => return Err("The server didn't answer for LAN Play in 15 s".into()),
    };
    let (ev_tx, ev_rx) = mpsc::channel();
    let (out_tx, mut out_rx) = tmpsc::unbounded_channel::<Vec<u8>>();
    let (stop, mut stopped) = watch::channel(false);
    *RX.lock().unwrap() = Some(ev_rx);
    *TX.lock().unwrap() = Some(out_tx);
    *STOP.lock().unwrap() = Some(stop);
    *SESSION.lock().unwrap() = None;
    crate::config::log(&format!("netpacket: LAN Play through the server for lobby {lobby}"));
    tokio::spawn(async move {
        let (mut wtx, mut wrx) = ws.split();
        loop {
            tokio::select! {
                m = wrx.next() => match m {
                    Some(Ok(Message::Binary(b))) if b.len() >= 2 => {
                        let from = u16::from_le_bytes([b[0], b[1]]);
                        let _ = ev_tx.send(Event::Packet(from, b[2..].to_vec()));
                        ARRIVED.store(true, std::sync::atomic::Ordering::Release);
                    }
                    Some(Ok(Message::Text(t))) => {
                        let v: serde_json::Value = serde_json::from_str(&t).unwrap_or_default();
                        let id = v["id"].as_u64().unwrap_or(0) as u16;
                        let _ = ev_tx.send(match v["t"].as_str() {
                            Some("you") => Event::You(id),
                            Some("join") => Event::Join(id),
                            Some("leave") => Event::Leave(id),
                            _ => continue,
                        });
                    }
                    Some(Ok(Message::Close(f))) => {
                        if let Some(f) = f.filter(|f| u16::from(f.code) >= 4000) {
                            crate::config::log(&format!("netpacket: the server refused ({} {})", u16::from(f.code), f.reason));
                        }
                        break;
                    }
                    Some(Ok(_)) => {}
                    Some(Err(_)) | None => break,
                },
                o = out_rx.recv() => match o {
                    Some(buf) => if wtx.send(Message::Binary(buf.into())).await.is_err() { break },
                    None => break,
                },
                _ = stopped.changed() => break,
            }
        }
        let _ = wtx.close().await;
        let _ = ev_tx.send(Event::Closed);
        crate::config::log("netpacket: LAN Play connection closed");
    });
    Ok(())
}

/// The game ended: drop the relay connection.
pub fn close() {
    if let Some(s) = STOP.lock().unwrap().take() {
        let _ = s.send(true);
    }
    *TX.lock().unwrap() = None;
}

/// Hand the core what came (without holding a lock while it runs: it may send from inside).
fn deliver() {
    let evs: Vec<Event> = match RX.lock().unwrap().as_ref() {
        Some(rx) => rx.try_iter().collect(),
        None => return,
    };
    if evs.is_empty() {
        return;
    }
    let Some(cb) = *CB.lock().unwrap() else { return };
    for ev in evs {
        let started = SESSION.lock().unwrap().is_some();
        unsafe {
            match ev {
                Event::You(id) if !started => {
                    *SESSION.lock().unwrap() = Some(id);
                    crate::config::log(&format!("netpacket: playing as {}", if id == 0 { "the host".to_string() } else { format!("client {id}") }));
                    (cb.start.unwrap())(id, send_cb, poll_cb);
                }
                Event::Join(id) if started => {
                    if let Some(f) = cb.connected {
                        f(id);
                    }
                }
                Event::Leave(id) if started => {
                    if let Some(f) = cb.disconnected {
                        f(id);
                    }
                }
                Event::Packet(from, data) if started => {
                    GOT.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                    (cb.receive.unwrap())(data.as_ptr() as *const c_void, data.len(), from)
                }
                Event::Closed => stop_session(&cb),
                _ => {}
            }
        }
    }
}

fn stop_session(cb: &Callback) {
    if SESSION.lock().unwrap().take().is_some() {
        if let Some(f) = cb.stop {
            unsafe { f() };
        }
    }
}

/// A LAN Play session is on (the core started one)
pub fn active() -> bool {
    SESSION.lock().unwrap().is_some()
}

/// Before each frame, on the engine's thread.
pub fn tick() {
    if RX.lock().unwrap().is_none() {
        return;
    }
    deliver();
    {
        let mut l = LOGGED.lock().unwrap();
        if l.is_none_or(|t| t.elapsed().as_secs() >= 10) {
            if l.is_some() {
                let (s, g) = (SENT.swap(0, std::sync::atomic::Ordering::Relaxed), GOT.swap(0, std::sync::atomic::Ordering::Relaxed));
                if s + g > 0 {
                    crate::config::log(&format!("netpacket: {s} packets out, {g} in (10 s)"));
                }
            }
            *l = Some(std::time::Instant::now());
        }
    }
    if SESSION.lock().unwrap().is_some() {
        if let Some(f) = CB.lock().unwrap().and_then(|c| c.poll) {
            unsafe { f() };
        }
    }
}

/// The game is over (before the core unloads): the core hears the session end.
pub fn end() {
    if let Some(cb) = *CB.lock().unwrap() {
        stop_session(&cb);
    }
    close();
    *RX.lock().unwrap() = None;
    *CB.lock().unwrap() = None;
}

unsafe extern "C" fn send_cb(_flags: c_int, buf: *const c_void, len: usize, to: u16) {
    if buf.is_null() || len == 0 {
        return; // (a flush: every packet goes at once)
    }
    let data = unsafe { std::slice::from_raw_parts(buf as *const u8, len) };
    let mut out = Vec::with_capacity(len + 2);
    out.extend_from_slice(&to.to_le_bytes());
    out.extend_from_slice(data);
    if let Some(tx) = TX.lock().unwrap().as_ref() {
        let _ = tx.send(out);
        SENT.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
    }
}

unsafe extern "C" fn poll_cb() {
    deliver();
}
