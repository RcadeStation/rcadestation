//! Folder games (PS3 discs as files, Wii U games in the "loadiine" form): the server
//! lists the folder's files and sends them as one tar stream (backend trees.py), which
//! is unpacked here as it arrives. Each file is written under a ".part" name and gets
//! its own once whole, so after an interruption the download goes on from the first
//! file that isn't there yet.

use crate::net::Progress;
use futures_util::StreamExt;
use serde::Deserialize;
use std::path::{Path, PathBuf};
use tokio::io::AsyncWriteExt;

#[derive(Deserialize)]
struct Listing {
    files: Vec<(String, u64)>,
}

/// "a/b/c" -> a path below dest, never above it (and no names Windows refuses).
pub(crate) fn below(dest: &Path, rel: &str) -> Option<PathBuf> {
    let mut p = dest.to_path_buf();
    let mut any = false;
    for part in rel.split(['/', '\\']) {
        if part.is_empty() || part == "." {
            continue;
        }
        if part == ".." {
            return None;
        }
        let clean: String = part.chars().map(|c| if "<>:\"|?*".contains(c) || c.is_control() { '_' } else { c }).collect();
        p.push(clean);
        any = true;
    }
    any.then_some(p)
}

pub(crate) fn have(dest: &Path, rel: &str, size: u64) -> bool {
    // (a file streamed only in part is its full size already: vdisk.rs, engine/stream.rs)
    below(dest, rel).map(|p| crate::engine::stream::complete(&p, size)).unwrap_or(false)
}

/// The folder game's file list from the server: (path in the folder, size).
pub async fn listing(http: &reqwest::Client, api: &str, token: &str, game_id: u64, part: &str) -> Result<Vec<(String, u64)>, String> {
    let l: Listing = http
        .get(format!("{api}/api/games/{game_id}/tree/{part}"))
        .bearer_auth(token)
        .send()
        .await
        .and_then(|r| r.error_for_status())
        .map_err(|e| format!("Couldn't get the game's file list: {e}"))?
        .json()
        .await
        .map_err(|e| format!("Unexpected file list from the server: {e}"))?;
    Ok(l.files)
}

/// Make `dest` hold the folder game's `part` ("game" or "update"). Progress counts bytes of the whole folder.
pub async fn fetch(http: &reqwest::Client, api: &str, token: &str, game_id: u64, part: &str, dest: &Path, progress: &Progress) -> Result<(), String> {
    let listing: Listing = http
        .get(format!("{api}/api/games/{game_id}/tree/{part}"))
        .bearer_auth(token)
        .send()
        .await
        .and_then(|r| r.error_for_status())
        .map_err(|e| format!("Couldn't get the game's file list: {e}"))?
        .json()
        .await
        .map_err(|e| format!("Unexpected file list from the server: {e}"))?;
    let total: u64 = listing.files.iter().map(|f| f.1).sum();
    let mut tries = 0;
    loop {
        let start = listing.files.iter().position(|(p, n)| !have(dest, p, *n)).unwrap_or(listing.files.len());
        let done: u64 = listing.files[..start].iter().map(|f| f.1).sum();
        progress.set(done, total);
        if start == listing.files.len() {
            return Ok(());
        }
        match stream_from(http, api, token, game_id, part, dest, start, done, total, progress).await {
            Ok(()) => tries = 0,
            Err(e) => {
                tries += 1;
                if tries >= 5 {
                    return Err(format!("The download kept breaking off ({e}). Press Play again to go on from here."));
                }
                tokio::time::sleep(std::time::Duration::from_secs(2 * tries)).await;
            }
        }
    }
}

#[allow(clippy::too_many_arguments)]
async fn stream_from(http: &reqwest::Client, api: &str, token: &str, game_id: u64, part: &str, dest: &Path, start: usize,
                     base: u64, total: u64, progress: &Progress) -> Result<(), String> {
    let r = http
        .get(format!("{api}/api/games/{game_id}/tar/{part}?start={start}"))
        .bearer_auth(token)
        .send()
        .await
        .and_then(|r| r.error_for_status())
        .map_err(|e| e.to_string())?;
    let mut body = r.bytes_stream();
    let mut t = Untar { dest: dest.to_path_buf(), buf: Vec::new(), state: State::Header, long_name: None, got: base, files_done: 0 };
    while let Some(chunk) = body.next().await {
        let chunk = chunk.map_err(|e| e.to_string())?;
        if t.feed(&chunk).await? {
            return Ok(());
        }
        progress.set(t.got, total);
    }
    Err("the stream ended early".into())
}

/// The folder's small files (under `max` bytes) that aren't here yet, fetched as tar streams
/// (one request for thousands of files: one at a time each cost a round trip). A run of small
/// files is streamed from its first one; the stream is dropped where a big file comes (those
/// are streamed piece by piece) and picked up again after it. `done(n)` is told each file's size.
pub async fn fetch_small(http: &reqwest::Client, tar_url: &str, token: &str, dest: &Path, files: &[(String, u64)], max: u64,
                         stop: &std::sync::atomic::AtomicBool, done: impl Fn(u64)) -> Result<(), String> {
    use std::sync::atomic::Ordering;
    let mut i = 0;
    let mut fails = 0;
    while i < files.len() {
        if stop.load(Ordering::SeqCst) {
            return Ok(());
        }
        if files[i].1 >= max || have(dest, &files[i].0, files[i].1) {
            i += 1;
            continue;
        }
        // the run: from i up to the next big file
        let end = (i..files.len()).find(|&j| files[j].1 >= max).unwrap_or(files.len());
        let r = http.get(format!("{tar_url}?start={i}")).bearer_auth(token).send().await.and_then(|r| r.error_for_status());
        let mut body = match r {
            Ok(r) => r.bytes_stream(),
            Err(e) => {
                fails += 1;
                if fails > 5 {
                    return Err(e.to_string());
                }
                tokio::time::sleep(std::time::Duration::from_secs(2)).await;
                continue;
            }
        };
        let mut t = Untar { dest: dest.to_path_buf(), buf: Vec::new(), state: State::Header, long_name: None, got: 0, files_done: 0 };
        let want = end - i;
        let mut told = 0;
        let mut broke = false;
        while t.files_done < want {
            if stop.load(Ordering::SeqCst) {
                return Ok(());
            }
            // (the game waiting on the server comes first)
            while crate::engine::stream::game_waiting() && !stop.load(Ordering::SeqCst) {
                tokio::time::sleep(std::time::Duration::from_millis(100)).await;
            }
            match body.next().await {
                Some(Ok(chunk)) => {
                    if t.feed(&chunk).await? {
                        break;
                    }
                }
                _ => {
                    broke = true;
                    break;
                }
            }
            while told < t.files_done.min(want) {
                done(files[i + told].1);
                told += 1;
            }
        }
        while told < t.files_done.min(want) {
            done(files[i + told].1);
            told += 1;
        }
        // (a file the game had fetched itself meanwhile was simply written again)
        i += t.files_done.min(want);
        if broke {
            fails += 1;
            if fails > 5 {
                return Err("the stream kept breaking off".into());
            }
            tokio::time::sleep(std::time::Duration::from_secs(2)).await;
        }
    }
    Ok(())
}

enum State {
    Header,
    Pax { left: u64, pad: u64, body: Vec<u8> },
    File { left: u64, pad: u64, part: PathBuf, path: PathBuf, f: tokio::fs::File },
    Skip { left: u64 },
}

struct Untar {
    dest: PathBuf,
    buf: Vec<u8>,
    state: State,
    long_name: Option<String>,
    got: u64,
    /// files unpacked whole so far
    files_done: usize,
}

fn octal(b: &[u8]) -> u64 {
    let s = std::str::from_utf8(b).unwrap_or("").trim_matches(|c: char| c == '\0' || c == ' ');
    u64::from_str_radix(s, 8).unwrap_or(0)
}

impl Untar {
    /// Unpack what arrived; true once the tar's end is reached.
    async fn feed(&mut self, mut data: &[u8]) -> Result<bool, String> {
        while !data.is_empty() || (matches!(self.state, State::Header) && self.buf.len() >= 512) {
            match &mut self.state {
                State::Header => {
                    let want = 512 - self.buf.len().min(512);
                    let take = want.min(data.len());
                    self.buf.extend_from_slice(&data[..take]);
                    data = &data[take..];
                    if self.buf.len() < 512 {
                        continue;
                    }
                    let h: Vec<u8> = self.buf.drain(..512).collect();
                    if h.iter().all(|&b| b == 0) {
                        return Ok(true);
                    }
                    let size = octal(&h[124..136]);
                    let pad = (512 - size % 512) % 512;
                    let kind = h[156];
                    let name = {
                        let end = h[..100].iter().position(|&b| b == 0).unwrap_or(100);
                        String::from_utf8_lossy(&h[..end]).to_string()
                    };
                    if kind == b'x' {
                        self.state = State::Pax { left: size, pad, body: vec![] };
                    } else if kind == b'0' || kind == 0 {
                        let rel = self.long_name.take().unwrap_or(name);
                        let path = below(&self.dest, &rel).ok_or_else(|| format!("a file with an unsafe name: {rel}"))?;
                        if let Some(d) = path.parent() {
                            tokio::fs::create_dir_all(d).await.map_err(|e| e.to_string())?;
                        }
                        let mut part = path.clone().into_os_string();
                        part.push(".part");
                        let part = PathBuf::from(part);
                        let f = tokio::fs::File::create(&part).await.map_err(|e| format!("Couldn't write {}: {e}", path.display()))?;
                        self.state = State::File { left: size, pad, part, path, f };
                    } else {
                        self.state = State::Skip { left: size + pad };
                    }
                }
                State::Pax { left, pad, body } => {
                    let take = (*left + *pad).min(data.len() as u64) as usize;
                    let keep = (*left as usize).min(take);
                    body.extend_from_slice(&data[..keep]);
                    *left -= keep as u64;
                    *pad -= (take - keep) as u64;
                    data = &data[take..];
                    if *left == 0 && *pad == 0 {
                        let text = String::from_utf8_lossy(body).to_string();
                        for line in text.lines() {
                            if let Some((_, kv)) = line.split_once(' ') {
                                if let Some(p) = kv.strip_prefix("path=") {
                                    self.long_name = Some(p.to_string());
                                }
                            }
                        }
                        self.state = State::Header;
                    }
                }
                State::File { left, pad, part, path, f } => {
                    let keep = (*left).min(data.len() as u64) as usize;
                    if keep > 0 {
                        f.write_all(&data[..keep]).await.map_err(|e| e.to_string())?;
                        *left -= keep as u64;
                        self.got += keep as u64;
                        data = &data[keep..];
                    }
                    let skip = (*pad).min(data.len() as u64) as usize;
                    if *left == 0 {
                        *pad -= skip as u64;
                        data = &data[skip..];
                    }
                    if *left == 0 && *pad == 0 {
                        f.flush().await.map_err(|e| e.to_string())?;
                        let (part, path) = (part.clone(), path.clone());
                        self.state = State::Header;
                        tokio::fs::rename(&part, &path).await.map_err(|e| e.to_string())?;
                        self.files_done += 1;
                    }
                }
                State::Skip { left } => {
                    let take = (*left).min(data.len() as u64) as usize;
                    *left -= take as u64;
                    data = &data[take..];
                    if *left == 0 {
                        self.state = State::Header;
                    }
                }
            }
        }
        Ok(false)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn unpacks_python_tar() {
        // made by: python3 -c "import tarfile..." (format=PAX, long and non-ASCII names)
        let dir = std::env::temp_dir().join(format!("rcade-untar-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let src = dir.join("src");
        std::fs::create_dir_all(&src).unwrap();
        let tarp = dir.join("t.tar");
        let long = "d/".to_string() + &"x".repeat(120) + "/Ünï.dat";
        let script = format!(
            "import tarfile,os\nos.makedirs(os.path.dirname('{s}/{l}'),exist_ok=True)\nopen('{s}/{l}','wb').write(os.urandom(70000))\nopen('{s}/a.bin','wb').write(b'abc'*1000)\n\
             t=tarfile.open('{t}','w',format=tarfile.PAX_FORMAT)\nt.add('{s}/a.bin','a.bin')\nt.add('{s}/{l}','{l}')\nt.close()",
            s = src.display(), l = long, t = tarp.display());
        assert!(std::process::Command::new("python3").arg("-c").arg(script).status().unwrap().success());
        let data = std::fs::read(&tarp).unwrap();
        let out = dir.join("out");
        let mut t = Untar { dest: out.clone(), buf: vec![], state: State::Header, long_name: None, got: 0, files_done: 0 };
        // in odd-sized pieces, as a network gives them
        let mut end = false;
        for c in data.chunks(777) {
            end = t.feed(c).await.unwrap();
            if end {
                break;
            }
        }
        assert!(end);
        assert_eq!(std::fs::read(out.join("a.bin")).unwrap(), std::fs::read(src.join("a.bin")).unwrap());
        assert_eq!(std::fs::read(out.join(&long)).unwrap(), std::fs::read(src.join(&long)).unwrap());
        let _ = std::fs::remove_dir_all(&dir);
    }
}
