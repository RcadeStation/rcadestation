//! Xbox System Link online, through the RcadeStation server (LAN Play for Xbox).
//!
//! xemu's "UDP tunnel" network backend sends every Ethernet frame the Xbox's network card puts
//! on the wire to one UDP address, and takes frames from it. That address is the app (a
//! loopback socket of its own), which carries the frames over the lobby's LAN Play relay
//! (backend/app/netpacket.py) to everyone else's app, and theirs to their xemu: as if all the
//! Xboxes shared one switch. The relay sends each frame to every other player (a hub; System
//! Link games find each other by broadcast, and only a few players are ever on one link).
//! xemu gives every Xbox its own MAC address (a random one in each new EEPROM), so the games
//! tell each other apart.

use futures_util::{SinkExt, StreamExt};
use std::sync::Mutex;
use tokio::net::UdpSocket;
use tokio::sync::watch;
use tokio_tungstenite::tungstenite::{client::IntoClientRequest, Message};

/// The link of the game that runs now (one at a time, as games are).
static CURRENT: Mutex<Option<watch::Sender<bool>>> = Mutex::new(None);

const EVERYONE: u16 = 0xFFFF;

fn log(s: &str) {
    crate::config::log(s);
}

/// Opens the link for a lobby. Answers xemu's own address and the app's (xemu's `bind_addr`
/// and `remote_addr`): xemu starts after this, so its port is picked here and left free.
pub async fn open(server: &str, lobby: &str, token: &str) -> Result<(String, String), String> {
    close();
    let app = UdpSocket::bind("127.0.0.1:0").await.map_err(|e| format!("couldn't open the System Link port ({e})"))?;
    let app_addr = app.local_addr().map_err(|e| e.to_string())?;
    let xemu_addr = {
        let probe = std::net::UdpSocket::bind("127.0.0.1:0").map_err(|e| e.to_string())?;
        probe.local_addr().map_err(|e| e.to_string())?
    };
    let base = server.trim_end_matches('/').replacen("https://", "wss://", 1).replacen("http://", "ws://", 1);
    let url = format!("{base}/api/lobbies/{lobby}/netpacket");
    let token = token.to_string();
    let (stop, mut rx) = watch::channel(false);
    *CURRENT.lock().unwrap() = Some(stop);
    log(&format!("xlink: lobby {lobby}: xemu {xemu_addr} <-> app {app_addr}"));
    tokio::spawn(async move {
        // (the server can drop a link, or a network blip end it: try again while the game runs)
        let mut tries = 0u32;
        while !*rx.borrow() {
            let r = tokio::select! {
                r = run(&app, xemu_addr, &url, &token) => r,
                _ = rx.changed() => break,
            };
            match r {
                Ok(()) => tries = 0,
                Err(e) => {
                    tries += 1;
                    log(&format!("xlink: {e}"));
                    if tries > 30 {
                        break;
                    }
                }
            }
            tokio::select! {
                _ = tokio::time::sleep(std::time::Duration::from_secs(2)) => {}
                _ = rx.changed() => break,
            }
        }
        log("xlink: closed");
    });
    Ok((xemu_addr.to_string(), app_addr.to_string()))
}

async fn run(app: &UdpSocket, xemu: std::net::SocketAddr, url: &str, token: &str) -> Result<(), String> {
    let mut req = url.into_client_request().map_err(|e| e.to_string())?;
    if let Ok(v) = format!("Bearer {token}").parse() {
        req.headers_mut().insert("Authorization", v);
    }
    let (ws, _) = tokio_tungstenite::connect_async_with_config(req, None, true).await.map_err(|e| format!("couldn't reach the server: {e}"))?;
    let (mut tx, mut rx) = ws.split();
    let mut buf = vec![0u8; 2048 + 2];
    let (mut up, mut down) = (0u64, 0u64);
    loop {
        tokio::select! {
            r = app.recv_from(&mut buf[2..]) => {
                let (n, _) = r.map_err(|e| e.to_string())?;
                buf[..2].copy_from_slice(&EVERYONE.to_le_bytes());
                tx.send(Message::binary(buf[..n + 2].to_vec())).await.map_err(|e| e.to_string())?;
                up += 1;
                if up == 1 || up % 5000 == 0 {
                    log(&format!("xlink: {up} frames out, {down} in"));
                }
            }
            m = rx.next() => match m {
                Some(Ok(Message::Binary(b))) if b.len() > 2 => {
                    let _ = app.send_to(&b[2..], xemu).await;
                    down += 1;
                    if down == 1 || down % 5000 == 0 {
                        log(&format!("xlink: {up} frames out, {down} in"));
                    }
                }
                Some(Ok(Message::Close(_))) | None => return Err("the server closed the link".into()),
                Some(Err(e)) => return Err(e.to_string()),
                _ => {}
            }
        }
    }
}

/// The same link for a core in the app's engine whose network card speaks Dolphin's "TAP
/// server" protocol (u16 LE length + frame on a TCP stream): the GameCube's Broadband Adapter.
/// Answers the app's address for the core (RCADE_BBA). The core connects when the game
/// starts its network card, and again after a drop.
pub async fn open_tap(server: &str, lobby: &str, token: &str) -> Result<String, String> {
    close();
    let lis = tokio::net::TcpListener::bind("127.0.0.1:0").await.map_err(|e| format!("couldn't open the LAN Play port ({e})"))?;
    let at = lis.local_addr().map_err(|e| e.to_string())?;
    let base = server.trim_end_matches('/').replacen("https://", "wss://", 1).replacen("http://", "ws://", 1);
    let url = format!("{base}/api/lobbies/{lobby}/netpacket");
    let token = token.to_string();
    let (stop, mut rx) = watch::channel(false);
    *CURRENT.lock().unwrap() = Some(stop);
    log(&format!("xlink: lobby {lobby}: network card at {at}"));
    tokio::spawn(async move {
        let mut tries = 0u32;
        while !*rx.borrow() {
            let r = tokio::select! {
                r = run_tap(&lis, &url, &token) => r,
                _ = rx.changed() => break,
            };
            if let Err(e) = r {
                tries += 1;
                log(&format!("xlink: {e}"));
                if tries > 30 {
                    break;
                }
            } else {
                tries = 0;
            }
            tokio::select! {
                _ = tokio::time::sleep(std::time::Duration::from_secs(2)) => {}
                _ = rx.changed() => break,
            }
        }
        log("xlink: closed");
    });
    Ok(at.to_string())
}

async fn run_tap(lis: &tokio::net::TcpListener, url: &str, token: &str) -> Result<(), String> {
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    let (sock, _) = lis.accept().await.map_err(|e| e.to_string())?;
    let _ = sock.set_nodelay(true);
    log("xlink: the network card connected");
    let (mut rd, mut wr) = sock.into_split();
    let mut req = url.into_client_request().map_err(|e| e.to_string())?;
    if let Ok(v) = format!("Bearer {token}").parse() {
        req.headers_mut().insert("Authorization", v);
    }
    let (ws, _) = tokio_tungstenite::connect_async_with_config(req, None, true).await.map_err(|e| format!("couldn't reach the server: {e}"))?;
    let (mut tx, mut rx) = ws.split();
    let (mut up, mut down) = (0u64, 0u64);
    let mut len = [0u8; 2];
    loop {
        tokio::select! {
            r = rd.read_exact(&mut len) => {
                r.map_err(|_| "the network card disconnected".to_string())?;
                let n = u16::from_le_bytes(len) as usize;
                let mut b = vec![0u8; n + 2];
                rd.read_exact(&mut b[2..]).await.map_err(|_| "the network card disconnected".to_string())?;
                b[..2].copy_from_slice(&EVERYONE.to_le_bytes());
                tx.send(Message::binary(b)).await.map_err(|e| e.to_string())?;
                up += 1;
                if up == 1 || up % 5000 == 0 {
                    log(&format!("xlink: {up} frames out, {down} in"));
                }
            }
            m = rx.next() => match m {
                Some(Ok(Message::Binary(b))) if b.len() > 2 => {
                    let f = &b[2..];
                    let mut out = Vec::with_capacity(f.len() + 2);
                    out.extend_from_slice(&(f.len() as u16).to_le_bytes());
                    out.extend_from_slice(f);
                    wr.write_all(&out).await.map_err(|_| "the network card disconnected".to_string())?;
                    down += 1;
                    if down == 1 || down % 5000 == 0 {
                        log(&format!("xlink: {up} frames out, {down} in"));
                    }
                }
                Some(Ok(Message::Close(_))) | None => return Err("the server closed the link".into()),
                Some(Err(e)) => return Err(e.to_string()),
                _ => {}
            }
        }
    }
}

pub fn close() {
    if let Some(s) = CURRENT.lock().unwrap().take() {
        let _ = s.send(true);
    }
}

/// LAN Play for the Switch: Eden joins its lobby's room (an Eden room the server runs,
/// backend/app/edenroom.py) at this app address ("Direct Connect"); the app carries Eden's
/// datagrams to the room over one websocket, and the room's back to Eden.
pub async fn open_room(server: &str, lobby: &str, token: &str) -> Result<String, String> {
    close();
    let sock = UdpSocket::bind("127.0.0.1:0").await.map_err(|e| format!("couldn't open the LAN Play port ({e})"))?;
    let at = sock.local_addr().map_err(|e| e.to_string())?;
    let base = server.trim_end_matches('/').replacen("https://", "wss://", 1).replacen("http://", "ws://", 1);
    let url = format!("{base}/api/lobbies/{lobby}/eden-room");
    let token = token.to_string();
    let (stop, mut rx) = watch::channel(false);
    *CURRENT.lock().unwrap() = Some(stop);
    log(&format!("xlink: lobby {lobby}: Eden's room at {at}"));
    tokio::spawn(async move {
        let mut tries = 0u32;
        while !*rx.borrow() {
            let r = tokio::select! {
                r = run_room(&sock, &url, &token) => r,
                _ = rx.changed() => break,
            };
            if let Err(e) = r {
                tries += 1;
                log(&format!("xlink: {e}"));
                if tries > 30 {
                    break;
                }
            } else {
                tries = 0;
            }
            tokio::select! {
                _ = tokio::time::sleep(std::time::Duration::from_secs(2)) => {}
                _ = rx.changed() => break,
            }
        }
        log("xlink: closed");
    });
    Ok(at.to_string())
}

async fn run_room(sock: &UdpSocket, url: &str, token: &str) -> Result<(), String> {
    let mut req = url.into_client_request().map_err(|e| e.to_string())?;
    if let Ok(v) = format!("Bearer {token}").parse() {
        req.headers_mut().insert("Authorization", v);
    }
    let (ws, _) = tokio_tungstenite::connect_async_with_config(req, None, true).await.map_err(|e| format!("couldn't reach the server: {e}"))?;
    let (mut tx, mut rx) = ws.split();
    let mut buf = vec![0u8; 65536];
    let mut eden: Option<std::net::SocketAddr> = None;
    let (mut up, mut down) = (0u64, 0u64);
    loop {
        tokio::select! {
            r = sock.recv_from(&mut buf) => {
                let (n, from) = r.map_err(|e| e.to_string())?;
                eden = Some(from);
                tx.send(Message::binary(buf[..n].to_vec())).await.map_err(|e| e.to_string())?;
                up += 1;
                if up == 1 || up % 5000 == 0 {
                    log(&format!("xlink: room: {up} out, {down} in"));
                }
            }
            m = rx.next() => match m {
                Some(Ok(Message::Binary(b))) => {
                    if let Some(to) = eden {
                        let _ = sock.send_to(&b, to).await;
                    }
                    down += 1;
                    if down == 1 || down % 5000 == 0 {
                        log(&format!("xlink: room: {up} out, {down} in"));
                    }
                }
                Some(Ok(Message::Close(_))) | None => return Err("the server closed the room's link".into()),
                Some(Err(e)) => return Err(e.to_string()),
                _ => {}
            }
        }
    }
}
