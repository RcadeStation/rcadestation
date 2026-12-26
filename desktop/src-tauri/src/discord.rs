//! Discord Rich Presence: while a game runs, the player's Discord shows the game itself as
//! what they're playing (its name in the member list, its box as the picture), with
//! RcadeStation as the small badge ("via RcadeStation"). Over Discord's local IPC
//! (a Unix socket, or a named pipe on Windows); nothing happens when Discord isn't running.
use std::io::{Read, Write};
use std::sync::mpsc;
use std::sync::OnceLock;
use std::time::Duration;

/// The RcadeStation application on Discord (its name heads the presence card).
const CLIENT_ID: &str = "1585841621319028879";
const ICON: &str = "https://raw.githubusercontent.com/RcadeStation/rcadestation/main/frontend/public/icon-512.png";

pub struct Game {
    pub title: String,
    pub system: String,
    pub cover: Option<String>,
    pub start: i64,
}

enum Msg {
    Show(Game),
    Clear,
}

static TX: OnceLock<mpsc::Sender<Msg>> = OnceLock::new();

fn sender() -> &'static mpsc::Sender<Msg> {
    TX.get_or_init(|| {
        let (tx, rx) = mpsc::channel::<Msg>();
        std::thread::Builder::new().name("discord".into()).spawn(move || worker(rx)).ok();
        tx
    })
}

/// Show this game as being played.
pub fn show(g: Game) {
    let _ = sender().send(Msg::Show(g));
}

/// Nothing being played any more.
pub fn clear() {
    let _ = sender().send(Msg::Clear);
}

pub fn activity(g: &Game) -> serde_json::Value {
    serde_json::json!({
        "type": 0,
        // the member list says "Playing <name>": the game, not the app (Discord takes the name from
        // here; status_display_type DETAILS was stored but not shown, tested 2026-12-25)
        "name": clip(&g.title),
        "status_display_type": 0,
        "details": clip(&g.system),
        "timestamps": { "start": g.start },
        "assets": {
            "large_image": g.cover.clone().unwrap_or_else(|| ICON.into()),
            "large_text": clip(&g.title),
            "small_image": ICON,
            "small_text": "via RcadeStation",
        },
    })
}

/// (Discord takes 2 to 128 characters per field)
fn clip(s: &str) -> String {
    let mut t: String = s.chars().take(128).collect();
    while t.chars().count() < 2 {
        t.push(' ');
    }
    t
}

fn worker(rx: mpsc::Receiver<Msg>) {
    let mut conn: Option<Conn> = None;
    for msg in rx {
        let payload = match &msg {
            Msg::Show(g) => serde_json::json!({ "pid": std::process::id(), "activity": activity(g) }),
            Msg::Clear => serde_json::json!({ "pid": std::process::id() }),
        };
        for _attempt in 0..2 {
            if conn.is_none() {
                conn = Conn::open();
                if conn.is_none() {
                    break;                   // (Discord isn't running)
                }
            }
            let c = conn.as_mut().unwrap();
            let cmd = serde_json::json!({ "cmd": "SET_ACTIVITY", "args": payload, "nonce": format!("{}", now_ms()) });
            if let Ok(r) = c.send(1, &cmd).and_then(|_| c.recv()) {
                // (what Discord made of it: an ERROR says why it was refused)
                match &msg {
                    Msg::Show(g) => crate::config::log(&format!("discord: showing {:?} / {:?}: {}", g.title, g.system, r["evt"].as_str().unwrap_or("ok"))),
                    Msg::Clear => crate::config::log("discord: cleared"),
                }
                if r["evt"] == "ERROR" {
                    crate::config::log(&format!("discord: refused: {}", r["data"]));
                }
                break;
            }
            conn = None;                     // (Discord restarted: once more on a new connection)
        }
    }
}

fn now_ms() -> u128 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_millis()).unwrap_or(0)
}

struct Conn {
    #[cfg(unix)]
    s: std::os::unix::net::UnixStream,
    #[cfg(windows)]
    s: std::fs::File,
}

impl Conn {
    fn open() -> Option<Conn> {
        for path in candidates() {
            #[cfg(unix)]
            let s = std::os::unix::net::UnixStream::connect(&path).ok().inspect(|s| {
                let _ = s.set_read_timeout(Some(Duration::from_secs(5)));
                let _ = s.set_write_timeout(Some(Duration::from_secs(5)));
            });
            #[cfg(windows)]
            let s = std::fs::OpenOptions::new().read(true).write(true).open(&path).ok();
            let Some(s) = s else { continue };
            let mut c = Conn { s };
            let hello = serde_json::json!({ "v": 1, "client_id": CLIENT_ID });
            if c.send(0, &hello).and_then(|_| c.recv()).is_ok() {
                crate::config::log("discord: connected");
                return Some(c);
            }
        }
        None
    }

    fn send(&mut self, op: u32, v: &serde_json::Value) -> std::io::Result<()> {
        let body = serde_json::to_vec(v)?;
        let mut f = Vec::with_capacity(body.len() + 8);
        f.extend_from_slice(&op.to_le_bytes());
        f.extend_from_slice(&(body.len() as u32).to_le_bytes());
        f.extend_from_slice(&body);
        self.s.write_all(&f)
    }

    fn recv(&mut self) -> std::io::Result<serde_json::Value> {
        let mut h = [0u8; 8];
        self.s.read_exact(&mut h)?;
        let op = u32::from_le_bytes(h[0..4].try_into().unwrap());
        let len = u32::from_le_bytes(h[4..8].try_into().unwrap()) as usize;
        let mut b = vec![0u8; len.min(1 << 20)];
        self.s.read_exact(&mut b)?;
        let v: serde_json::Value = serde_json::from_slice(&b).unwrap_or_default();
        if op == 2 || v["evt"] == "ERROR" {
            crate::config::log(&format!("discord: {}", v));
            return Err(std::io::Error::other("discord said no"));
        }
        Ok(v)
    }
}

/// Where Discord listens: its socket in the runtime folder (also Flatpak's, Snap's and
/// Vesktop's), or its named pipe on Windows.
fn candidates() -> Vec<std::path::PathBuf> {
    let mut out = Vec::new();
    #[cfg(unix)]
    {
        let mut bases: Vec<std::path::PathBuf> = ["XDG_RUNTIME_DIR", "TMPDIR", "TMP", "TEMP"].iter()
            .filter_map(|k| std::env::var_os(k).map(std::path::PathBuf::from)).collect();
        bases.push("/tmp".into());
        for b in bases {
            for sub in ["", "app/com.discordapp.Discord", "app/com.discordapp.DiscordCanary", "snap.discord", ".flatpak/dev.vencord.Vesktop/xdg-run"] {
                for i in 0..10 {
                    out.push(b.join(sub).join(format!("discord-ipc-{i}")));
                }
            }
        }
    }
    #[cfg(windows)]
    for i in 0..10 {
        out.push(format!(r"\\.\pipe\discord-ipc-{i}").into());
    }
    out
}

#[cfg(test)]
mod tests {
    #[test]
    fn the_game_is_the_title() {
        let a = super::activity(&super::Game { title: "Alundra on Sony PlayStation".into(), system: "Action role-playing · 1997".into(), cover: None, start: 1 });
        assert_eq!(a["name"], "Alundra on Sony PlayStation");
        assert_eq!(a["details"], "Action role-playing · 1997");
        assert_eq!(a["assets"]["small_text"], "via RcadeStation");
        assert!(a["assets"]["large_image"].as_str().unwrap().starts_with("https://"));
    }
}
