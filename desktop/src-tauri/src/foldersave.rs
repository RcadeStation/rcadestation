//! Saves that are folders (RPCS3's savedata/<dir>, Cemu's usr/save/.../<title>): one zip
//! per game in the server's save history. "Changed" is judged by the files themselves
//! (a digest of paths and contents), not the zip's bytes, so a save made on one PC and
//! unpacked on another isn't sent back as new.

use std::collections::{BTreeMap, BTreeSet};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

/// Every file below `dir`: (path from `base` with '/', full path).
fn files_below(base: &Path, dir: &Path, out: &mut Vec<(String, PathBuf)>) {
    for e in std::fs::read_dir(dir).into_iter().flatten().flatten() {
        let p = e.path();
        match e.metadata() {
            Ok(m) if m.is_dir() => files_below(base, &p, out),
            Ok(m) if m.is_file() => {
                if let Ok(rel) = p.strip_prefix(base) {
                    out.push((rel.to_string_lossy().replace('\\', "/"), p));
                }
            }
            _ => {}
        }
    }
}

/// The files of `dirs` (folders directly in `base`), sorted.
fn game_files(base: &Path, dirs: &BTreeSet<String>) -> Vec<(String, PathBuf)> {
    let mut out = Vec::new();
    for d in dirs {
        files_below(base, &base.join(d), &mut out);
    }
    out.sort();
    out
}

/// What the save is, whatever zip it came in: sha1 over each path and its contents.
pub fn digest(base: &Path, dirs: &BTreeSet<String>) -> String {
    let mut h = sha1_smol::Sha1::new();
    for (rel, p) in game_files(base, dirs) {
        let data = std::fs::read(&p).unwrap_or_default();
        h.update(rel.as_bytes());
        h.update(&[0]);
        h.update(sha1_smol::Sha1::from(&data).digest().to_string().as_bytes());
        h.update(&[0]);
    }
    h.digest().to_string()
}

/// The folders' files as a zip (None when there are none).
pub fn pack(base: &Path, dirs: &BTreeSet<String>) -> Result<Option<Vec<u8>>, String> {
    let files = game_files(base, dirs);
    if files.is_empty() {
        return Ok(None);
    }
    let mut z = zip::ZipWriter::new(std::io::Cursor::new(Vec::new()));
    let opts = zip::write::SimpleFileOptions::default()
        .compression_method(zip::CompressionMethod::Deflated)
        .last_modified_time(zip::DateTime::default());
    for (rel, p) in files {
        let data = std::fs::read(&p).map_err(|e| e.to_string())?;
        z.start_file(rel, opts).map_err(|e| e.to_string())?;
        z.write_all(&data).map_err(|e| e.to_string())?;
    }
    Ok(Some(z.finish().map_err(|e| e.to_string())?.into_inner()))
}

/// Puts a save zip in place: each folder in it replaces the one in `base` (a file the
/// game deleted since doesn't linger). Returns the folders.
pub fn unpack(base: &Path, data: &[u8]) -> Result<BTreeSet<String>, String> {
    let mut a = zip::ZipArchive::new(std::io::Cursor::new(data)).map_err(|e| format!("The save from the server isn't readable ({e})"))?;
    let mut tops = BTreeSet::new();
    for i in 0..a.len() {
        let f = a.by_index(i).map_err(|e| e.to_string())?;
        if let Some(t) = f.name().split('/').next().filter(|t| !t.is_empty() && *t != "..") {
            tops.insert(t.to_string());
        }
    }
    for t in &tops {
        let p = crate::tree::below(base, t).ok_or("Bad save folder name")?;
        let _ = std::fs::remove_dir_all(&p);
    }
    for i in 0..a.len() {
        let mut f = a.by_index(i).map_err(|e| e.to_string())?;
        if f.is_dir() {
            continue;
        }
        let dest = crate::tree::below(base, f.name()).ok_or("Bad file name in the save")?;
        if let Some(d) = dest.parent() {
            std::fs::create_dir_all(d).map_err(|e| e.to_string())?;
        }
        let mut buf = Vec::new();
        f.read_to_end(&mut buf).map_err(|e| e.to_string())?;
        std::fs::write(&dest, buf).map_err(|e| e.to_string())?;
    }
    Ok(tops)
}

/// Each folder in `base` with a digest of its files (to see which ones a session changed).
pub fn stamps(base: &Path) -> BTreeMap<String, String> {
    let mut out = BTreeMap::new();
    for e in std::fs::read_dir(base).into_iter().flatten().flatten() {
        if e.metadata().map(|m| m.is_dir()).unwrap_or(false) {
            let name = e.file_name().to_string_lossy().to_string();
            let d = digest(base, &[name.clone()].into());
            out.insert(name, d);
        }
    }
    out
}

/// What the app last synced for a game: the server's sha1, the files' digest, the folders.
#[derive(serde::Serialize, serde::Deserialize, Default, Clone)]
pub struct Synced {
    pub sha1: String,
    pub digest: String,
    pub dirs: BTreeSet<String>,
}

pub fn read_synced(save_dir: &Path) -> Option<Synced> {
    serde_json::from_slice(&std::fs::read(save_dir.join(".folder-synced")).ok()?).ok()
}

pub fn write_synced(save_dir: &Path, s: &Synced) {
    let _ = std::fs::create_dir_all(save_dir);
    let _ = std::fs::write(save_dir.join(".folder-synced"), serde_json::to_vec(s).unwrap());
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pack_unpack_digest() {
        let t = std::env::temp_dir().join(format!("rcade-fs-{}", std::process::id()));
        let (a, b) = (t.join("a"), t.join("b"));
        let _ = std::fs::remove_dir_all(&t);
        std::fs::create_dir_all(a.join("BLES02247-SAVE0/x")).unwrap();
        std::fs::write(a.join("BLES02247-SAVE0/PARAM.SFO"), b"sfo").unwrap();
        std::fs::write(a.join("BLES02247-SAVE0/x/DATA.BIN"), vec![7u8; 5000]).unwrap();
        std::fs::create_dir_all(a.join("OTHER")).unwrap();
        std::fs::write(a.join("OTHER/f"), b"not mine").unwrap();
        let dirs: BTreeSet<String> = ["BLES02247-SAVE0".to_string()].into();
        let z = pack(&a, &dirs).unwrap().unwrap();
        // the target has a stale file of the same save, and another game's save
        std::fs::create_dir_all(b.join("BLES02247-SAVE0")).unwrap();
        std::fs::write(b.join("BLES02247-SAVE0/OLD"), b"stale").unwrap();
        std::fs::create_dir_all(b.join("OTHER")).unwrap();
        std::fs::write(b.join("OTHER/f"), b"keep").unwrap();
        let got = unpack(&b, &z).unwrap();
        assert_eq!(got, dirs);
        assert_eq!(digest(&a, &dirs), digest(&b, &dirs));
        assert!(!b.join("BLES02247-SAVE0/OLD").exists());
        assert_eq!(std::fs::read(b.join("OTHER/f")).unwrap(), b"keep");
        // same files, same zip
        assert_eq!(pack(&b, &dirs).unwrap().unwrap(), z);
        let _ = std::fs::remove_dir_all(&t);
    }
}
