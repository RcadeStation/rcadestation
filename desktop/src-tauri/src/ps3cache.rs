//! Shared PS3 caches (the server's ps3cache.py): what RPCS3 compiled and recorded for a game
//! (its code for this CPU type, the firmware's, its shader programs), fetched before the game
//! starts so a player doesn't wait through what someone else already compiled; and, from an
//! admin or curator, the session's new files shared back afterwards.
use std::collections::HashSet;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::time::Duration;

/// Every file under RPCS3's cache folder, as paths with `/`.
pub fn listing(dir: &Path) -> HashSet<String> {
    let mut out = HashSet::new();
    let mut stack = vec![PathBuf::new()];
    while let Some(rel) = stack.pop() {
        let Ok(rd) = std::fs::read_dir(dir.join(&rel)) else { continue };
        for e in rd.flatten() {
            let r = rel.join(e.file_name());
            match e.file_type() {
                Ok(t) if t.is_dir() => stack.push(r),
                Ok(t) if t.is_file() => {
                    out.insert(r.to_string_lossy().replace('\\', "/"));
                }
                _ => {}
            }
        }
    }
    out
}

/// LLVM's name for this CPU, as RPCS3 writes it in its compiled files' names
/// (`v9-kusa-...-znver3.obj.gz`); from files already there, else worked out for AMD's Zen.
pub fn cpu_tag(files: &HashSet<String>) -> Option<String> {
    let re = regex::Regex::new(r"-([a-z0-9_.]+)\.obj(\.gz)?$").ok()?;
    for f in files {
        if let Some(c) = re.captures(f) {
            return Some(c[1].to_string());
        }
    }
    zen()
}

#[cfg(target_arch = "x86_64")]
fn zen() -> Option<String> {
    use std::arch::x86_64::__cpuid;
    let v = unsafe { __cpuid(0) };
    let vendor: Vec<u8> = [v.ebx, v.edx, v.ecx].iter().flat_map(|r| r.to_le_bytes()).collect();
    if vendor != b"AuthenticAMD" {
        return None;
    }
    let f = unsafe { __cpuid(1) }.eax;
    let family = ((f >> 8) & 0xf) + ((f >> 20) & 0xff);
    let model = ((f >> 4) & 0xf) | (((f >> 16) & 0xf) << 4);
    // (as LLVM's Host.cpp tells them apart)
    let name = match family {
        0x17 if (0x30..=0x3f).contains(&model) || (0x47..=0x4f).contains(&model) || (0x60..=0x7f).contains(&model)
            || (0x84..=0x87).contains(&model) || (0x90..=0xaf).contains(&model) => "znver2",
        0x17 => "znver1",
        0x19 if (0x10..=0x1f).contains(&model) || (0x60..=0x7f).contains(&model) || (0xa0..=0xaf).contains(&model) => "znver4",
        0x19 => "znver3",
        0x1a => "znver5",
        _ => return None,
    };
    Some(name.into())
}

#[cfg(not(target_arch = "x86_64"))]
fn zen() -> Option<String> {
    None
}

/// Files worth sharing: compiled code for this CPU and the recorded shader programs.
fn shareable(path: &str, cpu: &str) -> bool {
    let name = path.rsplit('/').next().unwrap_or("");
    (name.ends_with(&format!("-{cpu}.obj.gz")) || name.ends_with(&format!("-{cpu}.obj")))
        || (path.contains("/shaders_cache/raw/") && (name.ends_with(".fp") || name.ends_with(".vp")))
}

/// What the server has for this game that this PC doesn't: fetched into RPCS3's cache folder.
/// Returns (files added, whether this player may share theirs).
pub async fn pull(http: &reqwest::Client, server: &str, token: &str, gid: i64, dir: &Path, have: &HashSet<String>, cpu: Option<&str>)
    -> Result<(usize, bool), String> {
    let url = format!("{server}/api/desktop/ps3cache/{gid}");
    let r = http.get(&url).query(&[("cpu", cpu.unwrap_or(""))]).bearer_auth(token).timeout(Duration::from_secs(15))
        .send().await.map_err(|e| e.to_string())?;
    if r.status() == reqwest::StatusCode::NOT_FOUND {
        return Ok((0, false));                 // (an older server)
    }
    let m: serde_json::Value = r.error_for_status().map_err(|e| e.to_string())?.json().await.map_err(|e| e.to_string())?;
    let can_share = m["can_share"].as_bool().unwrap_or(false);
    let missing: Vec<String> = m["files"].as_array().into_iter().flatten()
        .filter_map(|f| f["path"].as_str().map(String::from))
        .filter(|p| !have.contains(p))
        .collect();
    if missing.is_empty() {
        return Ok((0, can_share));
    }
    let bytes = http.post(format!("{url}/fetch")).bearer_auth(token)
        .json(&serde_json::json!({"cpu": cpu.unwrap_or(""), "paths": missing}))
        .timeout(Duration::from_secs(600)).send().await.map_err(|e| e.to_string())?
        .error_for_status().map_err(|e| e.to_string())?.bytes().await.map_err(|e| e.to_string())?;
    let dir = dir.to_path_buf();
    let n = tokio::task::spawn_blocking(move || -> Result<usize, String> {
        let mut z = zip::ZipArchive::new(std::io::Cursor::new(bytes)).map_err(|e| e.to_string())?;
        let mut n = 0;
        for i in 0..z.len() {
            let mut f = z.by_index(i).map_err(|e| e.to_string())?;
            let Some(rel) = f.enclosed_name() else { continue };   // (never outside the folder)
            let dest = dir.join(rel);
            if dest.exists() {
                continue;
            }
            if let Some(p) = dest.parent() {
                std::fs::create_dir_all(p).map_err(|e| e.to_string())?;
            }
            let mut data = Vec::new();
            f.read_to_end(&mut data).map_err(|e| e.to_string())?;
            let part = dest.with_extension("part");
            std::fs::write(&part, &data).map_err(|e| e.to_string())?;
            std::fs::rename(&part, &dest).map_err(|e| e.to_string())?;
            n += 1;
        }
        Ok(n)
    }).await.map_err(|e| e.to_string())??;
    Ok((n, can_share))
}

/// The session's new compiled code and shader programs, shared with the server.
pub async fn push(http: &reqwest::Client, server: &str, token: &str, gid: i64, dir: &Path, before: &HashSet<String>, cpu: &str)
    -> Result<usize, String> {
    let new: Vec<String> = listing(dir).into_iter().filter(|p| !before.contains(p) && shareable(p, cpu)).collect();
    if new.is_empty() {
        return Ok(0);
    }
    let dir = dir.to_path_buf();
    let count = new.len();
    let body = tokio::task::spawn_blocking(move || -> Result<Vec<u8>, String> {
        let mut out = std::io::Cursor::new(Vec::new());
        {
            let mut z = zip::ZipWriter::new(&mut out);
            let opt = zip::write::SimpleFileOptions::default().compression_method(zip::CompressionMethod::Stored).large_file(true);
            let mut total = 0u64;
            for p in &new {
                let Ok(data) = std::fs::read(dir.join(p)) else { continue };
                total += data.len() as u64;
                if total > 900 * 1024 * 1024 {
                    break;
                }
                z.start_file(p.as_str(), opt).map_err(|e| e.to_string())?;
                z.write_all(&data).map_err(|e| e.to_string())?;
            }
            z.finish().map_err(|e| e.to_string())?;
        }
        Ok(out.into_inner())
    }).await.map_err(|e| e.to_string())??;
    let part = reqwest::multipart::Part::bytes(body).file_name("cache.zip").mime_str("application/zip").map_err(|e| e.to_string())?;
    let r = http.post(format!("{server}/api/desktop/ps3cache/{gid}")).query(&[("cpu", cpu)]).bearer_auth(token)
        .multipart(reqwest::multipart::Form::new().part("file", part))
        .timeout(Duration::from_secs(900)).send().await.map_err(|e| e.to_string())?
        .error_for_status().map_err(|e| e.to_string())?;
    let v: serde_json::Value = r.json().await.map_err(|e| e.to_string())?;
    crate::config::log(&format!("ps3 cache: {count} new files sent, {} kept by the server", v["added"]));
    Ok(v["added"].as_u64().unwrap_or(0) as usize)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_is_shared() {
        assert!(shareable("BLES02247/ppu-x-EBOOT.BIN/v9-kusa-a-0004YN-znver3.obj.gz", "znver3"));
        assert!(shareable("ppu-x-libfreetype.sprx/v9-kusa-a-0004YN-znver3.obj.gz", "znver3"));
        assert!(shareable("BLES02247/ppu-x-EBOOT.BIN/shaders_cache/raw/FB1D.fp", "znver3"));
        assert!(!shareable("BLES02247/ppu-x-EBOOT.BIN/shaders_cache/pipelines/vulkan/a.dat", "znver3"));
        assert!(!shareable("BLES02247/ppu-x-EBOOT.BIN/v9-kusa-a-0004YN-alderlake.obj.gz", "znver3"));
        let have: HashSet<String> = ["a/v9-kusa-q-0004YN-znver3.obj.gz".to_string()].into();
        assert_eq!(cpu_tag(&have).as_deref(), Some("znver3"));
    }
}

#[cfg(test)]
mod live {
    /// Against a real server: RCADE_T_SERVER, RCADE_T_GID, RCADE_T_ADMIN / RCADE_T_PLAYER (tokens),
    /// RCADE_T_FROM (a cache folder to share), RCADE_T_TO (an empty folder to fetch into).
    #[tokio::test]
    #[ignore]
    async fn round_trip() {
        let v = |k: &str| std::env::var(k).unwrap();
        let (server, gid) = (v("RCADE_T_SERVER"), v("RCADE_T_GID").parse::<i64>().unwrap());
        let (from, to) = (std::path::PathBuf::from(v("RCADE_T_FROM")), std::path::PathBuf::from(v("RCADE_T_TO")));
        let http = reqwest::Client::new();
        let all = super::listing(&from);
        let cpu = super::cpu_tag(&all).unwrap();
        // the admin's "session" made everything in the folder
        let sent = super::push(&http, &server, &v("RCADE_T_ADMIN"), gid, &from, &Default::default(), &cpu).await.unwrap();
        // a player can't share, but gets it all
        let (got, share) = super::pull(&http, &server, &v("RCADE_T_PLAYER"), gid, &to, &Default::default(), Some(&cpu)).await.unwrap();
        assert!(!share);
        let want: Vec<_> = all.iter().filter(|p| super::shareable(p, &cpu)).collect();
        println!("cpu {cpu}: {} shareable, {sent} kept by the server, {got} fetched", want.len());
        assert_eq!(got, want.len());
        for p in want {
            assert_eq!(std::fs::read(from.join(p)).unwrap(), std::fs::read(to.join(p)).unwrap(), "{p}");
        }
        // fetching again: nothing new
        let have = super::listing(&to);
        assert_eq!(super::pull(&http, &server, &v("RCADE_T_PLAYER"), gid, &to, &have, Some(&cpu)).await.unwrap().0, 0);
    }
}
