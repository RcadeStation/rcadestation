//! PSP ad hoc (wireless) play online, through the RcadeStation server.
//!
//! PPSSPP speaks two plain TCP protocols to one "ad hoc server" address: the PRO ad hoc server
//! (port 27312, players finding each other) and the aemu postoffice (27313, the game's own
//! traffic, so no player needs an open port). The server runs both for each lobby
//! (backend/app/adhoc.py), behind websockets, as Cloudflare and other proxies carry nothing
//! else. So the app listens on those two ports on a loopback address of its own and carries
//! each connection PPSSPP makes over one websocket to the server: bytes in order, a close for
//! a close. PPSSPP is pointed there by RCADE_PSP_ADHOC (cores/patches/ppsspp.py).

use futures_util::{SinkExt, StreamExt};
use std::sync::Mutex;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};
use tokio::sync::watch;
use tokio_tungstenite::tungstenite::{client::IntoClientRequest, Message};

const PORTS: [(u16, &str); 2] = [(27312, "ctl"), (27313, "po")];

/// The tunnel of the game that runs now (one at a time, as games are).
static CURRENT: Mutex<Option<watch::Sender<bool>>> = Mutex::new(None);

/// Opens the tunnel for a lobby and answers the loopback address PPSSPP should use.
/// Not 127.0.0.1: PPSSPP won't use a server at its own localhost address unless its built-in
/// one runs; and another address is tried when one is taken (another copy of the app).
pub async fn open(server: &str, lobby: &str, token: &str) -> Result<String, String> {
    close();
    let base = server.trim_end_matches('/').replacen("https://", "wss://", 1).replacen("http://", "ws://", 1);
    let (stop, rx) = watch::channel(false);
    for n in 2..=30u8 {
        let ip = format!("127.0.0.{n}");
        let mut ls = vec![];
        for (port, _) in PORTS {
            match TcpListener::bind((ip.as_str(), port)).await {
                Ok(l) => ls.push(l),
                Err(_) => break,
            }
        }
        if ls.len() < PORTS.len() {
            continue;
        }
        for (l, (_, kind)) in ls.into_iter().zip(PORTS) {
            let url = format!("{base}/api/lobbies/{lobby}/adhoc/{kind}");
            tokio::spawn(accept(l, url, token.to_string(), rx.clone()));
        }
        *CURRENT.lock().unwrap() = Some(stop);
        crate::config::log(&format!("adhoc: PSP wireless through {ip} for lobby {lobby}"));
        return Ok(ip);
    }
    Err("No free local address for PSP wireless play".into())
}

/// Ends the tunnel: its ports and every connection through it.
pub fn close() {
    if let Some(stop) = CURRENT.lock().unwrap().take() {
        let _ = stop.send(true);
    }
}

async fn accept(l: TcpListener, url: String, token: String, mut stop: watch::Receiver<bool>) {
    loop {
        tokio::select! {
            r = l.accept() => match r {
                Ok((sock, _)) => { tokio::spawn(pipe(sock, url.clone(), token.clone(), stop.clone())); }
                Err(_) => tokio::time::sleep(std::time::Duration::from_millis(100)).await,
            },
            _ = stop.changed() => return,
        }
    }
}

/// One connection of PPSSPP's, carried both ways until either end closes.
async fn pipe(sock: TcpStream, url: String, token: String, mut stop: watch::Receiver<bool>) {
    let _ = sock.set_nodelay(true);
    let mut req = match url.as_str().into_client_request() {
        Ok(r) => r,
        Err(_) => return,
    };
    if let Ok(v) = format!("Bearer {token}").parse() {
        req.headers_mut().insert("Authorization", v);
    }
    let ws = match tokio::time::timeout(std::time::Duration::from_secs(15), tokio_tungstenite::connect_async_with_config(req, None, true)).await {
        Ok(Ok((ws, _))) => ws,
        Ok(Err(e)) => {
            crate::config::log(&format!("adhoc: couldn't reach the server ({e})"));
            return;
        }
        Err(_) => {
            crate::config::log("adhoc: the server didn't answer in 15 s");
            return;
        }
    };
    let (mut wtx, mut wrx) = ws.split();
    let (mut r, mut w) = sock.into_split();
    let up = async {
        let mut buf = vec![0u8; 64 * 1024];
        loop {
            match r.read(&mut buf).await {
                Ok(0) | Err(_) => break,
                Ok(n) => {
                    if wtx.send(Message::Binary(buf[..n].to_vec().into())).await.is_err() {
                        break;
                    }
                }
            }
        }
        let _ = wtx.close().await;
    };
    let down = async {
        while let Some(m) = wrx.next().await {
            match m {
                Ok(Message::Binary(b)) => {
                    if w.write_all(&b).await.is_err() {
                        break;
                    }
                }
                Ok(Message::Close(f)) => {
                    if let Some(f) = f {
                        if u16::from(f.code) >= 4000 {
                            crate::config::log(&format!("adhoc: the server refused ({} {})", u16::from(f.code), f.reason));
                        }
                    }
                    break;
                }
                Ok(_) => {}
                Err(_) => break,
            }
        }
        let _ = w.shutdown().await;
    };
    tokio::select! {
        _ = up => {}
        _ = down => {}
        _ = stop.changed() => {}
    }
}
