//! Downloads (with progress) and unpacking emulator archives.

use futures_util::StreamExt;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use tokio::io::AsyncWriteExt;

pub const UA: &str = concat!("RcadeStation-Desktop/", env!("CARGO_PKG_VERSION"));

pub fn client() -> reqwest::Client {
    reqwest::Client::builder()
        .user_agent(UA)
        .connect_timeout(std::time::Duration::from_secs(15))
        // a server that stops sending (a stuck share behind it) fails a download in a
        // minute instead of leaving the game loading for ever
        .read_timeout(std::time::Duration::from_secs(60))
        .build()
        .expect("http client")
}

/// The client game data is fetched with (engine/stream.rs, vdisk.rs): one for the whole app,
/// so its connections to the server stay open between requests instead of each piece paying
/// for a new connection (and its TLS handshake). Used only from the app's main runtime
/// (tauri::async_runtime), which its pooled connections belong to.
pub fn data_client() -> reqwest::Client {
    static C: std::sync::OnceLock<reqwest::Client> = std::sync::OnceLock::new();
    C.get_or_init(|| {
        reqwest::Client::builder()
            .user_agent(UA)
            .connect_timeout(std::time::Duration::from_secs(15))
            .read_timeout(std::time::Duration::from_secs(60))
            .pool_max_idle_per_host(8)
            .pool_idle_timeout(std::time::Duration::from_secs(90))
            .tcp_nodelay(true)
            .build()
            .expect("http client")
    })
    .clone()
}

/// Where to fetch games from `server`: straight from it on this PC's local network when it's
/// there (backend fastpath.py: the addresses it was opened at directly, checked to be the
/// same server), else `server` itself. A server behind a tunnel otherwise sends every byte
/// out to the internet and back, even to a PC in the same house. Asked once every 10 minutes.
pub async fn fast_origin(server: &str, token: &str) -> String {
    use std::collections::HashMap;
    use std::time::{Duration, Instant};
    static CACHE: Mutex<Option<HashMap<String, (Instant, String)>>> = Mutex::new(None);
    let server = server.trim_end_matches('/').to_string();
    // (tests: as a PC elsewhere would, through the server's public address)
    if std::env::var_os("RCADE_NO_DIRECT").is_some() {
        return server;
    }
    if let Some((t, o)) = CACHE.lock().unwrap().as_ref().and_then(|m| m.get(&server)) {
        if t.elapsed() < Duration::from_secs(600) {
            return o.clone();
        }
    }
    #[derive(serde::Deserialize)]
    struct Lan {
        id: String,
        urls: Vec<String>,
    }
    let c = client();
    let lan: Option<Lan> = match c.get(format!("{server}/api/desktop/lan")).bearer_auth(token).timeout(Duration::from_secs(5)).send().await {
        Ok(r) if r.status().is_success() => r.json().await.ok(),
        _ => None,
    };
    let mut best = server.clone();
    if let Some(lan) = lan {
        // each address asked at once; the first in the server's order that answers as itself
        let mut tries = vec![];
        for u in lan.urls.iter().filter(|u| u.starts_with("http") && u.trim_end_matches('/') != server).take(4) {
            let (c, u, id) = (c.clone(), u.trim_end_matches('/').to_string(), lan.id.clone());
            tries.push(tokio::spawn(async move {
                #[derive(serde::Deserialize)]
                struct Id {
                    id: String,
                }
                let r = c.get(format!("{u}/api/desktop/lan-id")).timeout(Duration::from_millis(800)).send().await.ok()?;
                let got: Id = r.json().await.ok()?;
                (got.id == id).then_some(u)
            }));
        }
        for t in tries {
            if let Ok(Some(u)) = t.await {
                crate::config::log(&format!("net: games from {server} come straight from {u} (on this network)"));
                best = u;
                break;
            }
        }
    }
    CACHE.lock().unwrap().get_or_insert_with(HashMap::new).insert(server, (Instant::now(), best.clone()));
    best
}

/// An error with what caused it ("error sending request" alone says little).
pub fn why(e: &dyn std::error::Error) -> String {
    let mut out = e.to_string();
    let mut s = e.source();
    while let Some(x) = s {
        out.push_str(": ");
        out.push_str(&x.to_string());
        s = x.source();
    }
    out
}

/// Bytes done / total of the download running now, for the progress bar.
#[derive(Default, Clone)]
pub struct Progress(pub Arc<Mutex<(u64, u64)>>);

impl Progress {
    pub fn set(&self, done: u64, total: u64) {
        *self.0.lock().unwrap() = (done, total);
    }
    pub fn get(&self) -> (u64, u64) {
        *self.0.lock().unwrap()
    }
}

/// Download `url` to `dest` (through a .part file). With `token`, signs the
/// request for the RcadeStation server. Progress counts from `base` bytes, so
/// several files fill one bar.
pub async fn download(
    http: &reqwest::Client,
    url: &str,
    token: Option<&str>,
    dest: &Path,
    progress: &Progress,
    base: u64,
    total: u64,
) -> Result<u64, String> {
    if let Some(d) = dest.parent() {
        tokio::fs::create_dir_all(d).await.map_err(|e| e.to_string())?;
    }
    let mut req = http.get(url);
    if let Some(t) = token {
        req = req.bearer_auth(t);
    }
    let resp = req.send().await.map_err(|e| format!("Download failed: {e}"))?;
    if !resp.status().is_success() {
        return Err(format!("Download failed ({}): {url}", resp.status()));
    }
    let part = dest.with_extension(format!(
        "{}.part",
        dest.extension().and_then(|e| e.to_str()).unwrap_or("")
    ));
    let mut f = tokio::fs::File::create(&part).await.map_err(|e| e.to_string())?;
    let mut got: u64 = 0;
    let mut stream = resp.bytes_stream();
    while let Some(chunk) = stream.next().await {
        let chunk = chunk.map_err(|e| format!("Download interrupted: {e}"))?;
        f.write_all(&chunk).await.map_err(|e| e.to_string())?;
        got += chunk.len() as u64;
        progress.set(base + got, total.max(base + got));
    }
    f.flush().await.map_err(|e| e.to_string())?;
    drop(f);
    tokio::fs::rename(&part, dest).await.map_err(|e| e.to_string())?;
    Ok(got)
}

/// Size of a file on the server (HEAD), 0 when unknown.
pub async fn remote_size(http: &reqwest::Client, url: &str, token: Option<&str>) -> u64 {
    remote_size_checked(http, url, token).await.unwrap_or(0)
}

/// Size of a file on the server (HEAD): asked twice, 30 seconds each, before giving up
/// with why (a server whose game storage stopped answering never answers a HEAD).
pub async fn remote_size_checked(http: &reqwest::Client, url: &str, token: Option<&str>) -> Result<u64, String> {
    let mut last = String::new();
    for _ in 0..2 {
        let mut req = http.head(url).timeout(std::time::Duration::from_secs(30));
        if let Some(t) = token {
            req = req.bearer_auth(t);
        }
        match req.send().await {
            Ok(r) if r.status().is_success() => {
                return Ok(r
                    .headers()
                    .get(reqwest::header::CONTENT_LENGTH)
                    .and_then(|v| v.to_str().ok())
                    .and_then(|v| v.parse().ok())
                    .unwrap_or(0))
            }
            Ok(r) if r.status().is_client_error() => return Err(format!("the server answered {}", r.status())),
            Ok(r) => last = format!("the server answered {}", r.status()),
            Err(e) if e.is_timeout() => last = "the server didn't answer in 30 seconds".into(),
            Err(e) => last = why(&e),
        }
    }
    Err(last)
}

/// Unpack a .zip or .7z into `dest` (blocking: call from spawn_blocking).
pub fn extract(archive: &Path, dest: &Path) -> Result<(), String> {
    std::fs::create_dir_all(dest).map_err(|e| e.to_string())?;
    let name = archive.file_name().and_then(|n| n.to_str()).unwrap_or("").to_ascii_lowercase();
    if name.ends_with(".7z") {
        sevenz_rust2::decompress_file(archive, dest).map_err(|e| format!("Couldn't unpack {name}: {e}"))
    } else if name.ends_with(".zip") {
        let f = std::fs::File::open(archive).map_err(|e| e.to_string())?;
        let mut z = zip::ZipArchive::new(f).map_err(|e| format!("Couldn't unpack {name}: {e}"))?;
        z.extract(dest).map_err(|e| format!("Couldn't unpack {name}: {e}"))
    } else {
        Err(format!("Unknown archive type: {name}"))
    }
}

/// The first file under `dir` whose name matches (case-insensitive), depth-first.
pub fn find_file(dir: &Path, pred: &dyn Fn(&str) -> bool) -> Option<PathBuf> {
    let mut stack = vec![dir.to_path_buf()];
    while let Some(d) = stack.pop() {
        let Ok(rd) = std::fs::read_dir(&d) else { continue };
        let mut subdirs = vec![];
        for e in rd.flatten() {
            let p = e.path();
            if p.is_dir() {
                subdirs.push(p);
            } else if let Some(n) = p.file_name().and_then(|n| n.to_str()) {
                if pred(&n.to_ascii_lowercase()) {
                    return Some(p);
                }
            }
        }
        stack.extend(subdirs);
    }
    None
}

#[cfg(unix)]
pub fn make_executable(p: &Path) {
    use std::os::unix::fs::PermissionsExt;
    if let Ok(m) = std::fs::metadata(p) {
        let mut perm = m.permissions();
        perm.set_mode(perm.mode() | 0o755);
        let _ = std::fs::set_permissions(p, perm);
    }
}

#[cfg(not(unix))]
pub fn make_executable(_p: &Path) {}

#[cfg(test)]
mod reach_tests {
    #[tokio::test]
    #[ignore] // needs the internet
    async fn github_reachable() {
        let r = super::client().get("https://api.github.com/repos/RPCS3/rpcs3-binaries-linux/releases/latest").send().await;
        if let Err(e) = &r {
            let mut s: Option<&dyn std::error::Error> = Some(e);
            while let Some(x) = s { eprintln!("ERR: {x}"); s = x.source(); }
        }
        assert!(r.is_ok());
    }
}
